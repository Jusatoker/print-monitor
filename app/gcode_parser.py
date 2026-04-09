"""
G-code Parser & Reference Frame Generator
Parses G-code files to generate reference silhouette images for comparison,
and extracts embedded thumbnails.
"""

import base64
import io
import logging
import math
import re
from typing import Optional

import cv2
import numpy as np
from PIL import Image

logger = logging.getLogger("PrintMonitor.GcodeParser")


class GcodeReferenceGenerator:
    """Generates reference images from G-code for print comparison."""

    def __init__(self):
        self.layers: list[list[tuple]] = []  # List of layers, each containing line segments
        self.total_layers: int = 0
        self.bed_size_x: float = 235.0  # Default bed size (mm) — Centauri Carbon
        self.bed_size_y: float = 235.0
        self.thumbnail: Optional[np.ndarray] = None
        self.filename: str = ""
        self._current_x: float = 0.0
        self._current_y: float = 0.0
        self._current_z: float = 0.0
        self._current_e: float = 0.0
        self._is_extruding: bool = False
        self._image_size: int = 512  # Reference image resolution

    def parse_gcode(self, gcode_content: str) -> bool:
        """Parse G-code content and extract layers and thumbnail."""
        try:
            lines = gcode_content.split('\n')

            # Extract thumbnail first
            self.thumbnail = self._extract_thumbnail(lines)

            # Parse movement commands into layers
            current_layer_segments = []
            current_z = -1.0

            for line in lines:
                line = line.strip()
                if not line or line.startswith(';'):
                    # Check for layer change comments
                    if ';LAYER:' in line or ';LAYER_CHANGE' in line:
                        if current_layer_segments:
                            self.layers.append(current_layer_segments)
                            current_layer_segments = []
                    continue

                # Parse G0/G1 movement commands
                if line.startswith('G0 ') or line.startswith('G1 '):
                    params = self._parse_gcode_params(line)
                    new_x = params.get('X', self._current_x)
                    new_y = params.get('Y', self._current_y)
                    new_z = params.get('Z', self._current_z)
                    new_e = params.get('E', self._current_e)

                    # Detect layer change by Z movement
                    if new_z != current_z and new_z > current_z:
                        if current_layer_segments:
                            self.layers.append(current_layer_segments)
                            current_layer_segments = []
                        current_z = new_z

                    # Record extrusion moves (actual printing)
                    is_extrusion = new_e > self._current_e
                    if is_extrusion and (new_x != self._current_x or
                                         new_y != self._current_y):
                        current_layer_segments.append((
                            self._current_x, self._current_y,
                            new_x, new_y
                        ))

                    self._current_x = new_x
                    self._current_y = new_y
                    self._current_z = new_z
                    self._current_e = new_e

            # Don't forget the last layer
            if current_layer_segments:
                self.layers.append(current_layer_segments)

            self.total_layers = len(self.layers)
            logger.info(f"Parsed {self.total_layers} layers from G-code")
            return True

        except Exception as e:
            logger.error(f"Error parsing G-code: {e}", exc_info=True)
            return False

    def _parse_gcode_params(self, line: str) -> dict:
        """Parse parameters from a G-code line."""
        params = {}
        # Remove comments
        if ';' in line:
            line = line[:line.index(';')]

        for match in re.finditer(r'([XYZEFST])([+-]?\d*\.?\d+)', line):
            key = match.group(1)
            value = float(match.group(2))
            params[key] = value
        return params

    def _extract_thumbnail(self, lines: list) -> Optional[np.ndarray]:
        """Extract embedded PNG thumbnail from G-code comments."""
        thumbnail_data = []
        in_thumbnail = False
        thumbnail_format = None

        for line in lines:
            line = line.strip()

            # Check for various thumbnail markers used by different slicers
            if '; thumbnail begin' in line.lower() or \
               ';gimage:' in line.lower() or \
               '; png begin' in line.lower():
                in_thumbnail = True
                thumbnail_format = 'base64'
                # Check if data is on the same line (;gimage: format)
                if ':' in line and not line.lower().endswith('begin'):
                    b64_data = line.split(':', 1)[1].strip()
                    if b64_data:
                        thumbnail_data.append(b64_data)
                continue

            if in_thumbnail:
                if '; thumbnail end' in line.lower() or \
                   '; png end' in line.lower() or \
                   not line.startswith(';'):
                    in_thumbnail = False
                    break
                # Strip comment prefix and whitespace
                data_line = line.lstrip('; ').strip()
                if data_line:
                    thumbnail_data.append(data_line)

        if thumbnail_data:
            try:
                b64_str = ''.join(thumbnail_data)
                img_bytes = base64.b64decode(b64_str)
                img = Image.open(io.BytesIO(img_bytes))
                img_array = np.array(img.convert('RGB'))
                return cv2.cvtColor(img_array, cv2.COLOR_RGB2BGR)
            except Exception as e:
                logger.warning(f"Failed to decode thumbnail: {e}")

        return None

    def generate_layer_image(self, layer_index: int) -> Optional[np.ndarray]:
        """Generate a reference image for a specific layer."""
        if layer_index < 0 or layer_index >= len(self.layers):
            return None

        img = np.zeros((self._image_size, self._image_size, 3), dtype=np.uint8)

        # Calculate scaling to fit the bed onto the image
        margin = 20
        scale_x = (self._image_size - 2 * margin) / self.bed_size_x
        scale_y = (self._image_size - 2 * margin) / self.bed_size_y
        scale = min(scale_x, scale_y)

        def transform(x, y):
            px = int(x * scale + margin)
            py = int((self.bed_size_y - y) * scale + margin)  # Flip Y
            return (px, py)

        # Draw bed outline
        cv2.rectangle(img,
                      transform(0, self.bed_size_y),
                      transform(self.bed_size_x, 0),
                      (40, 40, 40), 1)

        # Draw all layers up to the current one (cumulative)
        for li in range(layer_index + 1):
            # Older layers are dimmer
            intensity = int(80 + (175 * li / max(layer_index, 1)))
            intensity = min(intensity, 255)
            color = (0, intensity, 0) if li < layer_index else (0, 255, 0)

            for segment in self.layers[li]:
                x1, y1, x2, y2 = segment
                pt1 = transform(x1, y1)
                pt2 = transform(x2, y2)
                cv2.line(img, pt1, pt2, color, 1)

        return img

    def generate_cumulative_image(self, up_to_layer: int) -> Optional[np.ndarray]:
        """Generate image showing all printed layers up to a given layer."""
        if up_to_layer < 0:
            return None
        up_to_layer = min(up_to_layer, len(self.layers) - 1)
        return self.generate_layer_image(up_to_layer)

    def generate_progress_image(self, progress_percent: float) -> Optional[np.ndarray]:
        """Generate reference image for a given progress percentage."""
        if self.total_layers == 0:
            return None
        layer_index = int((progress_percent / 100.0) * (self.total_layers - 1))
        layer_index = max(0, min(layer_index, self.total_layers - 1))
        return self.generate_cumulative_image(layer_index)

    def get_thumbnail(self) -> Optional[np.ndarray]:
        """Get the embedded thumbnail image."""
        return self.thumbnail

    def get_thumbnail_bytes(self) -> Optional[bytes]:
        """Get thumbnail as JPEG bytes."""
        if self.thumbnail is None:
            return None
        success, buffer = cv2.imencode('.jpg', self.thumbnail)
        if success:
            return buffer.tobytes()
        return None


def parse_gcode_file(filepath: str) -> Optional[GcodeReferenceGenerator]:
    """Parse a G-code file and return a reference generator."""
    try:
        with open(filepath, 'r', errors='ignore') as f:
            content = f.read()

        gen = GcodeReferenceGenerator()
        gen.filename = filepath
        if gen.parse_gcode(content):
            return gen
        return None
    except Exception as e:
        logger.error(f"Error reading G-code file {filepath}: {e}")
        return None


def parse_gcode_bytes(data: bytes, filename: str = "") -> Optional[GcodeReferenceGenerator]:
    """Parse G-code from bytes and return a reference generator."""
    try:
        content = data.decode('utf-8', errors='ignore')
        gen = GcodeReferenceGenerator()
        gen.filename = filename
        if gen.parse_gcode(content):
            return gen
        return None
    except Exception as e:
        logger.error(f"Error parsing G-code bytes: {e}")
        return None
