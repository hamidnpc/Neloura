import sys
import os
import threading
import time
from fastapi import FastAPI, Response, Body, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
import uvicorn
import uuid
from multiprocessing import Process, Manager
import numpy as np
import io
from astropy.io import fits
from astropy.wcs import WCS
from astropy.table import Table
from astropy.coordinates import SkyCoord
from astropy.coordinates import search_around_sky

import astropy.units as u
import json
from urllib.parse import quote
from pathlib import Path
import struct
import base64
import glob
import hashlib
import secrets
import random
import copy
from ast_test import AstInjectRequest, inject_sources, get_pixel_scale_from_header, AstPlotRequest, compute_ast_plot
import re
import matplotlib
matplotlib.use('Agg') 
import matplotlib.pyplot as plt
from matplotlib.backends.backend_agg import FigureCanvasAgg as FigureCanvas
from astropy.nddata import Cutout2D
from mpl_toolkits.axes_grid1.inset_locator import inset_axes
from matplotlib.colors import PowerNorm, LogNorm
from astropy.visualization import ImageNormalize
from regions import (
    Regions,
    CircleSkyRegion,
    CirclePixelRegion,
    EllipsePixelRegion,
    RectanglePixelRegion,
    RegularPolygonPixelRegion,
    PolygonPixelRegion,
    PixCoord,
)
import math
from reproject import reproject_interp
from spectral_cube import Projection
from astropy.io import fits as fits_io
from io import BytesIO
import threading
import queue
import tempfile
import shutil
from skimage.transform import resize
from pathlib import Path
import numpy as np
import io
from PIL import Image
import base64
import json
from fastapi import UploadFile, File
import re
import time
from types import SimpleNamespace 
from datetime import datetime
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures import ThreadPoolExecutor
from astropy.time import Time 
import psutil 
import asyncio 
import logging
import warnings
from astropy.visualization import simple_norm
import matplotlib as mpl
import functools
from pydantic import BaseModel
from typing import Optional, List, Literal, Union
from scipy.ndimage import zoom
from pydantic import BaseModel
from typing import Optional, List, Literal
from scipy.ndimage import zoom
from astropy.wcs import WCS as WCSpy
from astropy.wcs.utils import proj_plane_pixel_scales
import coding
from local_coding import router as local_coding_router
from settings_api import router as settings_router
plt.rcParams["font.family"] = "serif"
mpl.rcParams['mathtext.fontset'] = 'stix'
mpl.rcParams['mathtext.rm'] = 'serif'

#Global parameters

logger = logging.getLogger(__name__) # Create a logger instance

# Ensure INFO logs are visible in console and file unless overridden
def _configure_logging():
    try:
        level_name = os.getenv('NELOURA_LOG_LEVEL', 'INFO').upper()
        level = getattr(logging, level_name, logging.INFO)
        root = logging.getLogger()
        root.setLevel(level)
        logger.setLevel(level)

        fmt = logging.Formatter('[%(asctime)s] %(levelname)s %(name)s: %(message)s')

        # Stream handler to stdout
        if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
            sh = logging.StreamHandler(stream=sys.stdout)
            sh.setLevel(level)
            sh.setFormatter(fmt)
            root.addHandler(sh)

        # Optional file handler (simple: truncate if > 5MB, no backups)
        log_file = os.getenv('NELOURA_LOG_FILE', 'neloura.log')
        if log_file and not any(isinstance(h, logging.FileHandler) for h in root.handlers):
            try:
                try:
                    p = Path(log_file)
                    if p.exists() and p.is_file():
                        if p.stat().st_size > 5 * 1024 * 1024:
                            p.unlink()
                except Exception:
                    pass
                fh = logging.FileHandler(log_file)
                fh.setLevel(level)
                fh.setFormatter(fmt)
                root.addHandler(fh)
            except Exception:
                pass

        # Ensure uvicorn loggers also write to the same file
        try:
            for lname in ('uvicorn', 'uvicorn.error', 'uvicorn.access'):
                ul = logging.getLogger(lname)
                ul.setLevel(level)
                # Attach a file handler if not present
                has_file = any(isinstance(h, logging.FileHandler) for h in ul.handlers)
                if not has_file and log_file:
                    try:
                        # Do the same simple truncate logic
                        try:
                            p = Path(log_file)
                            if p.exists() and p.is_file():
                                if p.stat().st_size > 5 * 1024 * 1024:
                                    p.unlink()
                        except Exception:
                            pass
                        fh2 = logging.FileHandler(log_file)
                        fh2.setLevel(level)
                        fh2.setFormatter(fmt)
                        ul.addHandler(fh2)
                    except Exception:
                        pass
        except Exception:
            pass

        # Capture warnings -> logging
        try:
            logging.captureWarnings(True)
        except Exception:
            pass

        # Redirect stdout/stderr to logging so print() also goes to neloura.log
        # (guard so we don't wrap multiple times)
        try:
            if not getattr(sys, '_neloura_tee', False):
                class _StreamToLogger:
                    def __init__(self, _logger, _level):
                        self._logger = _logger
                        self._level = _level
                        self._buffer = ''
                    def write(self, message):
                        try:
                            msg = str(message)
                        except Exception:
                            msg = message
                        self._buffer += msg
                        while '\n' in self._buffer:
                            line, self._buffer = self._buffer.split('\n', 1)
                            line = line.rstrip('\r')
                            if line:
                                try:
                                    self._logger.log(self._level, line)
                                except Exception:
                                    pass
                    def flush(self):
                        if self._buffer:
                            try:
                                self._logger.log(self._level, self._buffer.rstrip('\r\n'))
                            except Exception:
                                pass
                            self._buffer = ''
                    # Some formatters (e.g., uvicorn) ask stdout.isatty() to enable colors
                    def isatty(self):
                        return False

                sys.stdout = _StreamToLogger(logging.getLogger('stdout'), logging.INFO)
                sys.stderr = _StreamToLogger(logging.getLogger('stderr'), logging.ERROR)
                sys._neloura_tee = True
        except Exception:
            pass
    except Exception:
        # Fall back silently; FastAPI/uvicorn default logging will still work
        pass

_configure_logging()

# --- Global Configuration Constants for Performance Tuning ---
MAX_SAMPLE_POINTS_FOR_DYN_RANGE = 50  # Lower to speed percentile on slow storage
# --- End Global Configuration Constants ---

# Prime psutil.cpu_percent() for non-blocking calls later
psutil.cpu_percent(interval=None)

# ==============================================================================
# --- NELOURA APPLICATION CONFIGURATION (FINAL & VERIFIED) ---
# ==============================================================================
# This section contains a comprehensive, verified list of all tunable parameters
# for the application, extracted directly from the source code.
# ==============================================================================

# ------------------------------------------------------------------------------
# I. Web Server & API Configuration
# ------------------------------------------------------------------------------
UVICORN_HOST = "127.0.0.1"
UVICORN_PORT = 8000
UVICORN_RELOAD_MODE = os.getenv("NELOURA_UVICORN_RELOAD", "0").lower() in {"1", "true", "yes", "on"}
DEFAULT_EXPORT_FORMAT = 'csv'
MAX_EXPORT_ROWS = 10000
CATALOG_COLUMN_ANALYSIS_SAMPLE_SIZE = 1000
SYSTEM_STATS_UPDATE_INTERVAL = 2
PROXY_DOWNLOAD_TIMEOUT = 60
FIND_FILES_TIMEOUT = 2.0
PEAK_FINDER_TIMEOUT = 300

# ------------------------------------------------------------------------------
# II. File System & Path Configuration
# ------------------------------------------------------------------------------
CATALOGS_DIRECTORY = 'catalogs'
UPLOADS_DIRECTORY = 'files/uploads'
PEAK_FINDER_OUTPUT_DIR=    'files/uploads'
CATALOG_MAPPINGS_FILE= 'catalog_mappings.json'
FILES_DIRECTORY= 'files'
BASE_FITS_PATH = f"{FILES_DIRECTORY}/"
FILES_ROOT = Path(FILES_DIRECTORY).resolve()
SEGMENTS_DIRECTORY = (Path(FILES_DIRECTORY) / 'segments').resolve()
SEGMENTS_DIRECTORY.mkdir(parents=True, exist_ok=True)
SEGMENT_DEFAULT_COLOR_MAP = 'labels'
FILES_ROOT = Path(FILES_DIRECTORY).resolve()
PSF_DIRECTORY = 'psf'
BASE_PSF_PATH = f"{PSF_DIRECTORY}/"
IMAGE_DIR = 'images'
#
# Admin mode: When True, the current process treats the caller as admin.
# You can also set environment variable NELOURA_ADMIN=true to enable.
ADMIN_MODE = os.getenv('NELOURA_ADMIN', '0').strip().lower() in ('1','true','yes','on')

# ----------------------------------------------------------------------------
# Uploads Maintenance Settings (Admin)
# ----------------------------------------------------------------------------
# Enable automatic cleaning of the uploads directory
UPLOADS_AUTO_CLEAN_ENABLE = True
# Interval in minutes between automatic clean operations
UPLOADS_AUTO_CLEAN_INTERVAL_MINUTES = 60


# ------------------------------------------------------------------------------
# III. FITS Image & Tile Processing
# ------------------------------------------------------------------------------
DEFAULT_HDU_INDEX = 0
IMAGE_TILE_SIZE_PX = 256
DYNAMIC_RANGE_PERCENTILES = {'q_min': 0.5, 'q_max': 99.5}

# ------------------------------------------------------------------------------
# IV. Algorithm & Processing Defaults
# ------------------------------------------------------------------------------
PEAK_FINDER_DEFAULTS = {
    'pix_across_beam': 5.0, 'min_beams': 1.0, 'beams_to_search': 1.0,
    'delta_rms': 3.0, 'minval_rms': 2.0, 'edge_clip': 1
}
# Matching radius used by `/source-properties/` when locating the nearest row.
# 1" proved too strict with small WCS/rounding differences between overlay clicks and table coords.
SOURCE_PROPERTIES_SEARCH_RADIUS_ARCSEC = 1.0
MAX_POINTS_FOR_FULL_HISTOGRAM = 1000
FITS_HISTOGRAM_DEFAULT_BINS = 100
CATALOG_ANALYSIS_HISTOGRAM_BINS = 20

RA_COLUMN_NAMES = ['PHANGS_RA','XCTR_DEG','cen_ra','ra', 'RA', 'Ra', 'right_ascension', 'RIGHT_ASCENSION', 'raj2000', 'RAJ2000']
DEC_COLUMN_NAMES = ['PHANGS_DEC','YCTR_DEG','cen_dec','dec', 'DEC', 'Dec', 'declination', 'DECLINATION', 'decj2000','dej2000', 'DECJ2000', 'dej2000', 'DEJ2000']
RGB_GALAXY_COLUMN_NAMES = ['gal_name','PHANGS_GALAXY','galaxy', 'galaxy_name', 'object_name', 'obj_name', 'target']
RGB_INVALID_GALAXY_NAMES = ['nan', 'none', '', 'unknown']


ra_columns= RA_COLUMN_NAMES
dec_columns= DEC_COLUMN_NAMES
RGB_RA_COLUMN_NAMES= RA_COLUMN_NAMES
RGB_DEC_COLUMN_NAMES= DEC_COLUMN_NAMES

SED_RA_COLUMN_NAMES = RA_COLUMN_NAMES
SED_DEC_COLUMN_NAMES =DEC_COLUMN_NAMES


STATIC_URL_PATH = 'static'
STATIC_DIRECTORY = str(Path(os.environ.get("NELOURA_STATIC_DIR", "static")).expanduser().resolve())
KERNELS_DIRECTORY = 'kernels'


# ------------------------------------------------------------------------------
# VI. Plotting & Visualization (RGB and SED)
# ------------------------------------------------------------------------------
# --- General Settings ---

# --- RGB Cutout Settings (`generate_rgb_cutouts`) ---
# in the function, not a single dictionary. These are the relevant values.
CUTOUT_SIZE_ARCSEC= 7.5
RGB_PANEL_TYPE_DEFAULT = "default"


# ------------------------------------------------------------------------------
# WCS (World Coordinate System) Settings
# ------------------------------------------------------------------------------
# Master toggle for WCS features across the app
WCS_ENABLE = True
# Automatically convert catalog RA/Dec to pixels using current image WCS
WCS_CATALOG_AUTO_CONVERT = True
# Apply X-axis reflection when PC1_1 < 0 in frontend transforms
WCS_REFLECTION_FIX = True
# Prefer CD matrix over PC when both are present
WCS_PREFER_CD = True
WCS_LABEL_MODE = "sexagesimal"  # or "degrees"
WCS_AXIS_COLOR = '#732a54'
WCS_TICK_COLOR = '#5b304b'
WCS_LABEL_TEXT_COLOR = 'rgba(255, 255, 255,0.6)'
WCS_LABEL_BG_COLOR = 'rgba(115, 42, 84,.6)'
WCS_LABEL_BG_ALPHA = 0.15

# Coordinate matching
RGB_COORDINATE_TOLERANCE_FACTOR = 3.0  # Cutout size divided by this factor for coordinate matching


# ------------------------------------------------------------------------------
# VI. RGB
# ------------------------------------------------------------------------------

# Figure layout
RGB_FIGURE_WIDTH = 9.2
RGB_FIGURE_HEIGHT = 2.3
RGB_SUBPLOT_ROWS = 1 # min alwasy 1
RGB_SUBPLOT_COLS = 4 # max always 4
RGB_TIGHT_LAYOUT_PAD = 0
RGB_TIGHT_LAYOUT_W_PAD = 0
RGB_TIGHT_LAYOUT_H_PAD = 0

# Panel styling
RGB_PANEL_BACKGROUND_COLOR = '#1e1e1e'
RGB_PANEL_SPINE_COLOR = '#383838'
RGB_TITLE_FONT_SIZE = 11
RGB_TITLE_COLOR = 'white'
RGB_TITLE_FONT_WEIGHT = 'bold'
RGB_TITLE_X_POSITION = 0.97
RGB_TITLE_Y_POSITION = 0.97
RGB_TITLE_BBOX_FACECOLOR = 'black'
RGB_TITLE_BBOX_ALPHA = 0.6

# RA/Dec marker styling
RGB_MARKER_SYMBOL = 'o'
RGB_MARKER_SIZE = 0.67  # arcsec
RGB_MARKER_EDGE_WIDTH = 1.5
RGB_MARKER_ALPHA = 0.8
RGB_MARKER_FACE_COLOR = 'none'  # 'none' for hollow markers, or any matplotlib color
RGB_MARKER_EDGE_COLOR = '#ff0000'  # edge/border color for marker outline (red)

# H-alpha display settings
RGB_HA_COLORMAP = 'gray'
RGB_HA_STRETCH = 'linear'
RGB_HA_PERCENTILE = 99.0


# Filter configurations (ids, display_name)
RGB_FILTERS = {
    "HST": {
        "RED": (["f814w", "814"], "F814W"),
        "GREEN": (["f555w", "555"], "F555W"), 
        "BLUE": (["f438w", "f435w", "438", "435"], "F438W/F435W"),
        "exclude_patterns": ["ha-img", "ha_img"]  # Exclude H-alpha composite files
    },
    "NIRCAM": {
        "RED": (["f360m", "360", "nircam_f360m"], "F360M"),
        "GREEN": (["f335m", "335", "nircam_f335m"], "F335M"),
        "BLUE": (["f300m", "300", "nircam_f300m"], "F300M"),
        "exclude_patterns": ["ha-img", "ha_img"]  # Exclude H-alpha composite files
    },
    "MIRI": {
        "RED": (["f2100w", "2100", "miri_f2100w"], "F2100W"),
        "GREEN": (["f1000w", "1000", "miri_f1000w"], "F1000W"),
        "BLUE": (["f770w", "770", "miri_f770w"], "F770W"),
        "exclude_patterns": ["ha-img", "ha_img"]  # Exclude H-alpha composite files
    },
    "HA": (["ha-img", "ha_img", "halpha", "h-alpha", "f657n", "f658n", "f656n"], "H-alpha")
}
# Bare "ha" must not be used as a filename needle: it matches every PHANGS path.
RGB_HA_FILE_IDENTIFIERS = ["ha-img", "ha_img", "halpha", "h-alpha", "f657n", "f658n", "f656n"]

TILE_CACHE_MAX_SIZE = int(os.getenv('TILE_CACHE_MAX_SIZE', '300'))
SED_HST_FILTERS = ['F275W', 'F336W', 'F438W', 'F555W', 'F814W']
SED_JWST_NIRCAM_FILTERS = ['F200W', 'F300M', 'F335M', 'F360M']
SED_JWST_MIRI_FILTERS = ['F770W', 'F1000W', 'F1130W', 'F2100W']
RGB_OPEN_HST_FILTERS = SED_HST_FILTERS
RGB_OPEN_JWST_FILTERS = SED_JWST_NIRCAM_FILTERS + SED_JWST_MIRI_FILTERS
RGB_OPEN_ALMA_FILTERS = ['CO21']
RGB_OPEN_FILTERS = RGB_OPEN_HST_FILTERS + ['HA'] + RGB_OPEN_JWST_FILTERS + RGB_OPEN_ALMA_FILTERS
RGB_OPEN_FILTER_WAVELENGTHS = {
    'F275W': 0.275,
    'F336W': 0.336,
    'F435W': 0.435,
    'F438W': 0.438,
    'F555W': 0.555,
    'HA': 0.6563,
    'F814W': 0.814,
    'F200W': 2.0,
    'F300M': 3.0,
    'F335M': 3.35,
    'F360M': 3.6,
    'F770W': 7.7,
    'F1000W': 10.0,
    'F1130W': 11.3,
    'F2100W': 21.0,
    'CO21': 1300.0,
}
RGB_OPEN_FILTER_ALIASES = {
    'F275W': ['F275W'],
    'F336W': ['F336W'],
    'F435W': ['F435W', 'F438W'],
    'F438W': ['F438W', 'F435W'],
    'F555W': ['F555W'],
    'HA': ['HA', 'H-alpha', 'Halpha', 'halpha', 'ha-img', 'ha_img', '_ha-img', '_ha_img'],
    'F814W': ['F814W'],
    'F200W': ['F200W', '200', 'jwst_f200w', 'nircam_f200w'],
    'F300M': ['F300M', '300', 'jwst_f300m', 'nircam_f300m'],
    'F335M': ['F335M', '335', 'jwst_f335m', 'nircam_f335m'],
    'F360M': ['F360M', '360', 'jwst_f360m', 'nircam_f360m'],
    'F770W': ['F770W', '770', '770w', 'jwst_f770w', 'miri_f770w'],
    'F1000W': ['F1000W', '1000', '1000w', 'jwst_f1000w', 'miri_f1000w'],
    'F1130W': ['F1130W', '1130', '1130w', 'jwst_f1130w', 'miri_f1130w'],
    'F2100W': ['F2100W', '2100', '2100w', 'jwst_f2100w', 'miri_f2100w'],
    'CO21': ['CO21', 'co21', '12m+7m+tp_co21_broad_mom0', '_12m+7m+tp_co21_broad_mom0.fits'],
}
RGB_OPEN_EXAMPLE_SETS = {
    "hst": {
        "label": "HST",
        "filters": ["F336W", "F555W", "F814W"],
        "description": "PHANGS-HST optical RGB",
        "candidates": [
            "ic1954", "ic5332", "ngc0628", "ngc1087", "ngc1097", "ngc1300",
            "ngc1317", "ngc1365", "ngc1385", "ngc1433", "ngc1512", "ngc1559",
            "ngc1566", "ngc1672", "ngc1792", "ngc2775", "ngc2835", "ngc2903",
            "ngc3351", "ngc3627", "ngc4254", "ngc4298", "ngc4303", "ngc4321",
            "ngc4535", "ngc4536", "ngc4548", "ngc4569", "ngc4571", "ngc4654",
            "ngc4689", "ngc4826", "ngc5068", "ngc5248", "ngc6744", "ngc0685",
            "ngc7496",
        ],
    },
    "nircam": {
        "label": "NIRCam",
        "filters": ["F360M", "F335M", "F300M"],
        "description": "PHANGS-JWST NIRCam RGB",
        "candidates": [
            "ic5332", "ngc0628", "ngc1087", "ngc1300", "ngc1365", "ngc1385",
            "ngc1433", "ngc1512", "ngc1566", "ngc1672", "ngc2835", "ngc3351",
            "ngc3627", "ngc4254", "ngc4303", "ngc4321", "ngc4535", "ngc5068",
            "ngc7496",
        ],
    },
    "miri": {
        "label": "MIRI",
        "filters": ["F2100W", "F1000W", "F770W"],
        "description": "PHANGS-JWST MIRI RGB",
        "candidates": [
            "ic5332", "ngc0628", "ngc1087", "ngc1300", "ngc1365", "ngc1385",
            "ngc1433", "ngc1512", "ngc1566", "ngc1672", "ngc2835", "ngc3351",
            "ngc3627", "ngc4254", "ngc4303", "ngc4321", "ngc4535", "ngc5068",
            "ngc7496",
        ],
    },
    "hstJwst": {
        "label": "HST + JWST",
        "filters": ["F336W", "F555W", "F814W", "F770W"],
        "description": "PHANGS-HST optical plus JWST F770W composite",
        "candidates": [
            "ic5332", "ngc0628", "ngc1087", "ngc1300", "ngc1365", "ngc1385",
            "ngc1433", "ngc1512", "ngc1566", "ngc1672", "ngc2835", "ngc3351",
            "ngc3627", "ngc4254", "ngc4303", "ngc4321", "ngc4535", "ngc5068",
            "ngc7496",
        ],
    },
    "hstAlma": {
        "label": "HST + ALMA",
        "filters": ["F336W", "F555W", "F814W", "CO21"],
        "description": "PHANGS-HST optical plus ALMA CO(2-1) composite",
        "candidates": [
            "ic1954", "ic5332", "ngc0628", "ngc1087", "ngc1097", "ngc1300",
            "ngc1317", "ngc1365", "ngc1385", "ngc1433", "ngc1512", "ngc1559",
            "ngc1566", "ngc1672", "ngc1792", "ngc2775", "ngc2835", "ngc2903",
            "ngc3351", "ngc3627", "ngc4254", "ngc4298", "ngc4303", "ngc4321",
            "ngc4535", "ngc4536", "ngc4548", "ngc4569", "ngc4571", "ngc4654",
            "ngc4689", "ngc4826", "ngc5068", "ngc5248", "ngc6744", "ngc0685",
            "ngc7496",
        ],
    },
    "jwstAlma": {
        "label": "JWST + ALMA",
        "filters": ["F2100W", "F1000W", "F770W", "CO21"],
        "description": "PHANGS-JWST MIRI plus ALMA CO(2-1) composite",
        "candidates": [
            "ic5332", "ngc0628", "ngc1087", "ngc1300", "ngc1365", "ngc1385",
            "ngc1433", "ngc1512", "ngc1566", "ngc1672", "ngc2835", "ngc3351",
            "ngc3627", "ngc4254", "ngc4303", "ngc4321", "ngc4535", "ngc5068",
            "ngc7496",
        ],
    },
    "hstHa": {
        "label": "HST + Hα",
        "filters": ["F336W", "F555W", "F814W", "HA"],
        "description": "PHANGS-HST optical plus Hα composite",
        "candidates": [
            "ic5332", "ngc0628", "ngc1087", "ngc1300", "ngc1365", "ngc1385",
            "ngc1433", "ngc1512", "ngc1566", "ngc1672", "ngc2835", "ngc3351",
            "ngc3627", "ngc4254", "ngc4303", "ngc4321", "ngc4535", "ngc5068",
            "ngc7496",
        ],
    },
}
RGB_OPEN_CHANNELS_BY_COUNT = {
    1: ['r'],
    2: ['g', 'r'],
    3: ['b', 'g', 'r'],
    4: ['b', 'g', 'r', 'c4'],
    5: ['b', 'g', 'r', 'c4', 'c5'],
}


# Panel titles and labels
RGB_HST_SHORT_TITLE = "HST"
RGB_NIRCAM_SHORT_TITLE = "NIRCam"
RGB_MIRI_SHORT_TITLE = "MIRI"
RGB_HA_SHORT_TITLE = "H-alpha"
RGB_PANEL_FULL_TITLE_TEMPLATE = "{short} ({galaxy})"
RGB_HA_PANEL_FULL_TITLE_TEMPLATE = "HST {short} ({galaxy})"

# Default scaling parameters
RGB_DEFAULT_Q_MIN = 0.5
RGB_DEFAULT_Q_MAX = 99.4

# File output settings
RGB_OUTPUT_DPI = 300
RGB_DEFAULT_GALAXY_NAME = "UnknownGalaxy"
RGB_FILENAME_PREFIX = "RGB_Cutouts"
RGB_ALLOWED_FILENAME_CHARS = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_ '
RGB_FILENAME_REPLACEMENT_CHAR = '_'
RGB_IMSHOW_ASPECT = 'equal'
RGB_FILENAME_TEMPLATE = "{prefix}_{galaxy}_RA{ra:.4f}_DEC{dec:.4f}_{timestamp}.png"

# RGB file search and cutout configuration
RGB_FILE_SEARCH_PATTERNS = [
    "{base_dir}/*{needle}*.fits",
    "{base_dir}/**/*{needle}*.fits",
]
RGB_TOKEN_EXTEND_TEMPLATES = [
    "{base_dir}/*{token}*{needle}*.fits",
    "{base_dir}/**/*{token}*{needle}*.fits",
]
RGB_WCS_PREP_FILTERS = SED_JWST_NIRCAM_FILTERS + SED_JWST_MIRI_FILTERS
RGB_CUTOUT_MODE = 'partial'
RGB_CUTOUT_FILL_VALUE = np.nan
RGB_SKIP_NON_CELESTIAL_WCS = True
RGB_USE_FIRST_MATCH = True

# Panel indices # ordering!!!
RGB_HST_PANEL_INDEX = 0
RGB_NIRCAM_PANEL_INDEX = 1
RGB_MIRI_PANEL_INDEX = 2
RGB_HA_PANEL_INDEX = 3


# Default scaling percentiles
RGB_DISPLAY_DEFAULT_Q_MIN = 12.0
RGB_DISPLAY_DEFAULT_Q_MAX = 99.8

# HST-specific scaling percentiles
RGB_DISPLAY_HST_MIN_PERCENTILE = 5
RGB_DISPLAY_HST_FIRST_SOURCE_MAX_PERCENTILE = 99.4

# NIRCam-specific scaling percentiles  
RGB_DISPLAY_NIRCAM_MIN_PERCENTILE = 5
RGB_DISPLAY_NIRCAM_MAX_PERCENTILE = 99.7

# MIRI-specific scaling percentiles
RGB_DISPLAY_MIRI_MIN_PERCENTILE = 5
RGB_DISPLAY_MIRI_MAX_PERCENTILE = 99.3



SED_RGB_MIRI_COMPOSITE_MAX_PERCENTILE = 99.3            # Max value for MIRI RGB composite creation
SED_RGB_MIRI_COMPOSITE_MIN_PERCENTILE= 5

SED_RGB_NIRCAM_COMPOSITE_MAX_PERCENTILE = 99.7          # Max value for NIRCam RGB composite creation
SED_RGB_NIRCAM_COMPOSITE_MIN_PERCENTILE = 5         # Max value for NIRCam RGB composite creation

SED_RGB_HST_COMPOSITE_MAX_PERCENTILE = 99.4         # Max value for HST RGB composite scaling
SED_RGB_HST_COMPOSITE_MIN_PERCENTILE = 5             # Min value for HST RGB composite scaling


# Image processing constants
RGB_DISPLAY_OUTPUT_SCALE_FACTOR = 255
RGB_DISPLAY_NAN_REPLACEMENT_VALUE = 0

# Panel type identifiers
RGB_PANEL_TYPE_HST = "hst"
RGB_PANEL_TYPE_NIRCAM = "nircam"
RGB_PANEL_TYPE_MIRI = "miri"
RGB_PANEL_TYPE_DEFAULT = "default"

# Channel indices for RGB mapping
RGB_CHANNEL_RED = 0
RGB_CHANNEL_GREEN = 1
RGB_CHANNEL_BLUE = 2

# RGB array dimensions
RGB_IMAGE_CHANNELS = 3



# ------------------------------------------------------------------------------
# VI. SED
# ------------------------------------------------------------------------------


# ------------------------------------------------------------------------------
# V. Caching Configuration
# ------------------------------------------------------------------------------

# --- SED Plot Settings (`generate_sed_optimized`) ---
# Figure and Main Plot

# Main Plot Axes, Grid, and Text
SED_X_LABEL = "Wavelength (μm)"
SED_Y_LABEL = "Flux (uJy)"

# General plot and label configuration
SED_LEGEND_LOC = 'lower right'
SED_LEGEND_BBOX_ANCHOR = (0.67, 0.0)
SED_XTICK_ROTATION_DEGREES = 45
SED_INSET_RIGHT_MARGIN = 0.05
SED_CUTOUT_BASE_Y = 0.945
SED_XSCALE = 'log'
SED_YSCALE = 'log'
SED_XTICK_LABEL_DECIMALS = 2
SED_XTICK_LABEL_FORMAT = "{w:.2f}"
SED_INFO_BOX_FACE_ALPHA = 1.0
SED_INFO_BOX_FACE_COLOR = 'white'
SED_SAVEFIG_BBOX_INCHES = 'tight'

# Series labels and colors
SED_OBS_LABEL = 'Observed'
SED_BKG_SUB_LABEL = 'BKG-Subtracted'
SED_OBS_COLOR = 'purple'
SED_BKG_SUB_COLOR = 'blue'
SED_ERRORBAR_ECOLOR = 'gray'
SED_MARKER_FMT = 'o'

# Default names and labels
SED_DEFAULT_GALAXY_NAME = "UnknownGalaxy"
SED_RGB_LABEL_NIRCAM = 'NIRCam'
SED_RGB_LABEL_MIRI = 'MIRI'
SED_RGB_LABEL_HST = 'HST'
SED_RGB_LABEL_COLOR = 'white'
SED_INFO_BOX_BOXSTYLE = 'round'
SED_FILENAME_TEMPLATE = "SED_RA{ra:.4f}_DEC{dec:.4f}.png"
SED_HA_TITLE = r'HST H$\alpha$'


# SED Generation Parameters
SED_COORDINATE_TOLERANCE = 0.0003

# Catalog column templates for flux, background, and error
SED_FLUX_COLUMN_TEMPLATE = "{filter}"
SED_BKG_COLUMN_TEMPLATE = "{filter}_bkg"
SED_ERR_COLUMN_TEMPLATE = "{filter}_err"

# CIGALE column patterns by instrument group
SED_CIGALE_COLUMN_PATTERNS = {
    'HST': [
        "best.hst.wfc3.{filter}",
        "best.hst.wfc.{filter}",
        "best.hst_{filter}",
    ],
    'NIRCAM': [
        "best.jwst.nircam.{filter}",
    ],
    'MIRI': [
        "best.jwst.miri.{filter}",
    ],
}

# Filter wavelengths and names
SED_FILTER_WAVELENGTHS = [0.275, 0.336, 0.438, 0.555, 0.814, 2.0, 3.0, 3.35, 3.6, 7.7, 10.0, 11.3, 21]
SED_FILTER_NAMES = ['F275W', 'F336W', 'F438W', 'F555W', 'F814W', 'F200W', 'F300M', 'F335M', 'F360M', 'F770W', 'F1000W', 'F1130W', 'F2100W']
SED_FILTER_WAVELENGTHS_EXTENDED = [0.275, 0.336, 0.438, 0.555, 0.814, 2.0, 3.0, 3.35, 3.6, 7.7, 10.0, 11.3, 11.4, 11.5, 21, 21.5]
SED_FILTER_WAVELENGTH_BY_NAME = {
    'F275W': 0.275, 'NUV': 0.275,
    'F336W': 0.336, 'U': 0.336,
    'F438W': 0.438, 'F435W': 0.438, 'B': 0.438,
    'F555W': 0.555, 'V': 0.555,
    'F814W': 0.814, 'I': 0.814,
    'F200W': 2.0,
    'F300M': 3.0,
    'F335M': 3.35,
    'F360M': 3.6,
    'F770W': 7.7,
    'F1000W': 10.0,
    'F1130W': 11.3,
    'F2100W': 21.0,
}
SED_FILTER_COLUMN_ALIASES = {
    'F275W': ['NUV'],
    'NUV': ['F275W'],
    'F336W': ['U'],
    'U': ['F336W'],
    'F438W': ['B', 'F435W'],
    'F435W': ['B', 'F438W'],
    'B': ['F438W', 'F435W'],
    'F555W': ['V'],
    'V': ['F555W'],
    'F814W': ['I'],
    'I': ['F814W'],
}
SED_CANONICAL_FILTER_NAME = {
    'NUV': 'F275W',
    'U': 'F336W',
    'B': 'F438W',
    'V': 'F555W',
    'I': 'F814W',
    'F435W': 'F438W',
}
SED_CUTOUT_WAVELENGTH_BY_FILTER = {
    name: wave for name, wave in zip(SED_FILTER_NAMES, SED_FILTER_WAVELENGTHS_EXTENDED[:len(SED_FILTER_NAMES)])
}

# Filter categories


# CIGALE multiplier # from mJy to uJy
SED_CIGALE_MULTIPLIER = 1000

# Catalog column names
SED_COL_GALAXY = 'galaxy'

# Plot configuration
SED_FIGURE_SIZE_WIDTH = 9
SED_FIGURE_SIZE_HEIGHT = 3.5
SED_DPI = 300
SED_MARKERSIZE = 9
SED_CAPSIZE = 4
SED_ALPHA = 0.4
SED_X_LIM_MIN = 0.25
SED_X_LIM_MAX = 23
SED_FONTSIZE_LABELS = 12
SED_FONTSIZE_TICKS = 10
SED_FONTSIZE_TITLE = 8
SED_FONTSIZE_INFO = 12

CIRCLE_COLOR = 'red'
CIRCLE_LINEWIDTH = 0.5
SED_CUTOUT_CMAP = 'gray'

# Cutout configuration
SED_CUTOUT_SIZE_ARCSEC = 2.5
SED_CIRCLE_RADIUS_ARCSEC = 0.67
SED_INSET_WIDTH = '80%'
SED_INSET_HEIGHT = '80%'
SED_INSET_BBOX_SIZE = 0.19
SED_RGB_WIDTH = '40%'
SED_RGB_HEIGHT = '40%'
SED_RGB_BBOX_SIZE = 0.62

# X-axis offsets for cutout positioning
SED_X_OFFSETS = [0.002, 0.02, 0.023, 0.032, 0.009, -0.07, -0.083, -0.045, 0.001, -0.10, -0.0955, -0.06, 0.007, -0.7, -1, -0.885]
SED_CUTOUT_X_OFFSET_BY_FILTER = {
    name: offset for name, offset in zip(SED_FILTER_NAMES, SED_X_OFFSETS[:len(SED_FILTER_NAMES)])
}

# RGB composite positioning
SED_RGB_NIRCAM_X = -0.17
SED_RGB_NIRCAM_Y = 0.52
SED_RGB_MIRI_X = -0.073
SED_RGB_MIRI_Y = 0.52
SED_RGB_HST_X = -0.17
SED_RGB_HST_Y = 0.28

# RGB filter assignments
SED_NIRCAM_RED_FILTER = 'F360M'
SED_NIRCAM_GREEN_FILTER = 'F335M'
SED_NIRCAM_BLUE_FILTER = 'F300M'

SED_MIRI_RED_FILTER = 'F2100W'
SED_MIRI_GREEN_FILTER = 'F1000W'
SED_MIRI_BLUE_FILTER = 'F770W'

SED_HST_RED_FILTERS =  ['F814W']
SED_HST_BLUE_FILTER = ['F438W', 'F435W']
SED_HST_GREEN_FILTER = ['F555W']

# Ha file patterns
SED_HA_PATTERNS = [
    f"{FILES_DIRECTORY}/*ha-img.fits",
    f"{FILES_DIRECTORY}/hlsp_*ha-img.fits", 
    f"{FILES_DIRECTORY}/*_ha-*.fits",
    f"{FILES_DIRECTORY}/*-ha-*.fits",
    f"{FILES_DIRECTORY}/*halpha*.fits"
]

# Token-extend templates for H-alpha patterns
SED_HA_TOKEN_EXTEND_TEMPLATES = [
    "{base_dir}/*{token}*ha-img.fits",
    "{base_dir}/**/*{token}*ha-img.fits",
    "{base_dir}/*{token}*_ha-*.fits",
    "{base_dir}/**/*{token}*_ha-*.fits",
    "{base_dir}/*{token}*-ha-*.fits",
    "{base_dir}/**/*{token}*-ha-*.fits",
    "{base_dir}/*{token}*halpha*.fits",
    "{base_dir}/**/*{token}*halpha*.fits",
]
# Ha wavelength and positioning
SED_HA_WAVELENGTH = 21.5
SED_HA_X_OFFSET = -0.7
SED_HA_Y_POSITION = 0.72
# Processing configuration
SED_MAX_WORKERS_FILES = 8

# Percentile values and gamma for image normalization (used by cutout insets)
# - SED_SQRT_NORM_GAMMA controls the gamma used in PowerNorm for sqrt-like stretch
# - Per-instrument percentiles set the vmax for normalization
SED_NIRCAM_MIRI_CUTOUT_DISPLAY_MAX_PERCENTILE = 99.7  # Max value for NIRCam/MIRI individual cutout display
SED_HST_CUTOUT_DISPLAY_MAX_PERCENTILE = 99.97         # Max value for HST individual cutout display
SED_SQRT_NORM_GAMMA = 0.5                             # Gamma for sqrt_norm (PowerNorm)

# Normalization strategy for SED cutout insets
# Options:
# - 'power': uses PowerNorm with SED_SQRT_NORM_GAMMA
# - 'linear': no special norm, just vmin/vmax
# - 'log': uses LogNorm with vmin>0
SED_NORM_MODE = 'linear'
SED_NORM_MODE_BY_GROUP = {
    # Override per group; falls back to SED_NORM_MODE if not present
    'HST': 'power',
    'NIRCAM': 'linear',
    'MIRI': 'linear',
    'HA': 'power',
}
# Uppercased filter name to mode mapping, e.g., { 'F555W': 'linear' }
SED_NORM_MODE_BY_FILTER = {}
SED_HA_CUTOUT_DISPLAY_MAX_PERCENTILE = 99.9           # Max value for H-alpha cutout display with sqrt norm
SED_CO_CONTOUR_LOW_LEVEL_PERCENTILE = 70              # Low level percentile for CO contours
SED_CO_CONTOUR_MID_LEVEL_PERCENTILE = 80              # Mid level percentile for CO contours
SED_CO_CONTOUR_HIGH_LEVEL_PERCENTILE = 98             # High level percentile for CO contours
SED_HA_CONTOUR_HIGH_LEVEL_PERCENTILE = 99             # High level percentile for H-alpha contours
# File selection and exclusion patterns
SED_EXCLUDED_HA_TOKENS_FOR_CONTINUUM = ['_ha-img', '_ha_', '-ha-', '-ha.fits']
# File search patterns and aliases per filter
SED_FILE_SEARCH_PATTERNS = [
    "{base_dir}/*{needle}*.fits",
    "{base_dir}/**/*{needle}*.fits",
]
SED_FILTER_ALIASES = {
    # Use lowercase needles here; base filter name will be added automatically
    'F275W': ['nuv'],
    'NUV': ['f275w'],
    'F336W': ['u'],
    'U': ['f336w'],
    'F438W': ['f435w', 'b'],
    'F435W': ['f438w', 'b'],
    'B': ['f438w', 'f435w'],
    'F555W': ['v'],
    'V': ['f555w'],
    'F814W': ['i'],
    'I': ['f814w'],
}

# Contour settings
SED_CONTOUR_LINEWIDTH = 0.3
SED_CONTOUR_ALPHA = 0.5
SED_GAUSSIAN_FILTER_SIGMA = 4

# Async cutout processing (process_cutouts_async / process_single_cutout)
SED_ASYNC_CONCURRENCY = 3
SED_ASYNC_XNORM_BASE = 0.1
SED_ASYNC_XNORM_STEP = 0.07

# Info box settings
SED_INFO_BOX_X = 0.98
SED_INFO_BOX_Y = 0.05
SED_RGB_TEXT_X = 0.63
SED_RGB_TEXT_Y = 0.83
SED_RGB_TEXT_X_ALT = 0.4
# ------------------------------------------------------------------------------
# VII. I/O Mitigations (Server Performance)
# ------------------------------------------------------------------------------
# When storage has poor random-read performance (see fio results), reduce disk
# pressure by promoting image slices to RAM or by warming the OS page cache.
# These can be overridden via environment variables at runtime.
ENABLE_IN_MEMORY_FITS = os.getenv('ENABLE_IN_MEMORY_FITS', '1') in ('1', 'true', 'True')
# Conservative defaults baked into code; still overridable by env vars
IN_MEMORY_FITS_MAX_MB = int(os.getenv('IN_MEMORY_FITS_MAX_MB', '8000'))  # cap per promoted 2D slice
IN_MEMORY_FITS_RAM_FRACTION = float(os.getenv('IN_MEMORY_FITS_RAM_FRACTION', '0.7'))
ENABLE_PAGECACHE_WARMUP = os.getenv('ENABLE_PAGECACHE_WARMUP', '1') in ('1', 'true', 'True')
PAGECACHE_WARMUP_CHUNK_ROWS = int(os.getenv('PAGECACHE_WARMUP_CHUNK_ROWS', '4096'))
def _neloura_is_colab() -> bool:
    """Detect Google Colab so Colab-only performance defaults can be applied."""
    if os.getenv('NELOURA_IN_COLAB', '') in ('1', 'true', 'True'):
        return True
    try:
        import google.colab  # type: ignore  # noqa: F401
        return True
    except Exception:
        return False

_NELOURA_IS_COLAB = _neloura_is_colab()
# On Colab the FITS file usually lives on a slow Drive/FUSE mount, so read it
# into RAM once instead of paying per-tile random-read latency. Leave other
# environments (servers, local disk) on the existing 'auto' policy.
IN_MEMORY_FITS_MODE = os.getenv('IN_MEMORY_FITS_MODE', 'always' if _NELOURA_IS_COLAB else 'auto')  # 'auto' | 'always' | 'never'
RANDOM_READ_BENCH_SAMPLES = int(os.getenv('RANDOM_READ_BENCH_SAMPLES', '128'))
RANDOM_READ_CHUNK_BYTES = int(os.getenv('RANDOM_READ_CHUNK_BYTES', '4096'))
RANDOM_READ_THRESHOLD_MBPS = float(os.getenv('RANDOM_READ_THRESHOLD_MBPS', '20'))


# Dynamic range and warmup tuning
FITS_OPTIMIZE_ON_FIRST_ACCESS = os.getenv('FITS_OPTIMIZE_ON_FIRST_ACCESS', '1') in ('1', 'true', 'True')
FITS_WARMUP_ON_INIT = os.getenv('FITS_WARMUP_ON_INIT', '1' if _NELOURA_IS_COLAB else '0') in ('1', 'true', 'True')


CPU_COUNT = os.cpu_count() or 4

# Tile rendering: Higher concurrency since we're often waiting on I/O
# Ceph benefit: More concurrent requests can overlap I/O wait times
TILE_EXECUTOR_WORKERS = 32

# Tile render concurrency: Aggressive for Ceph since rendering is CPU-bound after I/O
# Each tile render is independent and can utilize different CPU cores
TILE_RENDER_CONCURRENCY = 8

# FITS initialization: Conservative for Ceph to avoid overwhelming storage
# Too many concurrent file opens can hurt Ceph performance
FITS_INIT_CONCURRENCY = 2

# Ceph-specific I/O settings
CEPH_READ_AHEAD_KB = int(os.getenv('CEPH_READ_AHEAD_KB', '1024'))  # 1MB read-ahead
CEPH_MAX_CONCURRENT_READS = int(os.getenv('CEPH_MAX_CONCURRENT_READS', str(max(4, min(16, CPU_COUNT)))))

OMP_NUM_THREADS = int(os.getenv('OMP_NUM_THREADS', str(max(2, CPU_COUNT // 2))))
OPENBLAS_NUM_THREADS = int(os.getenv('OPENBLAS_NUM_THREADS', str(max(2, CPU_COUNT // 2))))
MKL_NUM_THREADS = int(os.getenv('MKL_NUM_THREADS', str(max(2, CPU_COUNT // 2))))
NUMEXPR_NUM_THREADS = int(os.getenv('NUMEXPR_NUM_THREADS', str(max(2, CPU_COUNT // 2))))

ENABLE_IN_MEMORY_FITS = os.getenv('ENABLE_IN_MEMORY_FITS', '1') in ('1', 'true', 'True')
IN_MEMORY_FITS_MAX_MB = int(os.getenv('IN_MEMORY_FITS_MAX_MB', '20000'))  # Increased from 12000
IN_MEMORY_FITS_RAM_FRACTION = float(os.getenv('IN_MEMORY_FITS_RAM_FRACTION', '0.8'))  # More aggressive
ENABLE_PAGECACHE_WARMUP = os.getenv('ENABLE_PAGECACHE_WARMUP', '1') in ('1', 'true', 'True')
PAGECACHE_WARMUP_CHUNK_ROWS = int(os.getenv('PAGECACHE_WARMUP_CHUNK_ROWS', '8192'))  # Larger chunks

RANDOM_READ_THRESHOLD_MBPS = float(os.getenv('RANDOM_READ_THRESHOLD_MBPS', '10'))  # Higher threshold
DYN_RANGE_STRATEGY = os.getenv('DYN_RANGE_STRATEGY', 'central')  # Always use central for Ceph
DYN_RANGE_CENTRAL_SIZE = int(os.getenv('DYN_RANGE_CENTRAL_SIZE', '256'))  # Larger central region

# FITS Tile Info timeout: Extend for potentially slower first-time access on Ceph
FITS_TILE_INFO_TIMEOUT = int(os.getenv('FITS_TILE_INFO_TIMEOUT', '120'))  # 2 minutes

# ------------------------------------------------------------------------------
# Shared I/O optimization helpers (app-wide)
# ------------------------------------------------------------------------------
def _random_read_bench_global(arr: np.ndarray, samples: int = RANDOM_READ_BENCH_SAMPLES) -> float:
    try:
        h, w = int(arr.shape[0]), int(arr.shape[1])
        rng = np.random.default_rng(12345)
        t0 = time.perf_counter()
        total_bytes = 0
        for _ in range(samples):
            y = rng.integers(0, max(1, h))
            x = rng.integers(0, max(1, w))
            y0 = max(0, int(y) - 8)
            y1 = min(h, y0 + 16)
            x0 = max(0, int(x) - 32)
            x1 = min(w, x0 + 64)
            _ = float(np.sum(arr[y0:y1, x0:x1]))
            total_bytes += (y1 - y0) * (x1 - x0) * arr.dtype.itemsize
        elapsed = max(time.perf_counter() - t0, 1e-6)
        return float((total_bytes / (1024*1024)) / elapsed)
    except Exception:
        return 0.0
def _is_memmap_backed(arr: np.ndarray) -> bool:
    try:
        if isinstance(arr, np.memmap):
            return True
        base = getattr(arr, 'base', None)
        # Walk base chain to detect memmap-backed ndarray views (e.g., after flip/stride)
        while isinstance(base, np.ndarray):
            if isinstance(base, np.memmap):
                return True
            base = getattr(base, 'base', None)
        return False
    except Exception:
        return False

def _should_promote_global(arr: np.ndarray, required_bytes: int) -> bool:
    if not ENABLE_IN_MEMORY_FITS:
        return False
    vmem = psutil.virtual_memory()
    allow_bytes = int(IN_MEMORY_FITS_RAM_FRACTION * getattr(vmem, 'available', 0))
    max_bytes = IN_MEMORY_FITS_MAX_MB * 1024 * 1024
    cap_bytes = min(allow_bytes if allow_bytes > 0 else 0, max_bytes)
    if cap_bytes <= 0 or required_bytes <= 0 or required_bytes > cap_bytes:
        return False
    if IN_MEMORY_FITS_MODE == 'always':
        return True
    if IN_MEMORY_FITS_MODE == 'never':
        return False
    # If this array is backed by a memmap (even if it's an ndarray view), bias towards promotion
    if _is_memmap_backed(arr) and IN_MEMORY_FITS_MODE in ('auto', 'always'):
        # Skip expensive probe on clearly memmap-backed data when mode is aggressive
        if IN_MEMORY_FITS_MODE == 'always':
            return True
        bench_mbps = _random_read_bench_global(arr)
        logger.info(f"[FITS I/O] random-read probe (global): {bench_mbps:.2f} MiB/s (threshold {RANDOM_READ_THRESHOLD_MBPS} MiB/s)")
        return bench_mbps < RANDOM_READ_THRESHOLD_MBPS
    bench_mbps = _random_read_bench_global(arr)
    logger.info(f"[FITS I/O] random-read probe (global): {bench_mbps:.2f} MiB/s (threshold {RANDOM_READ_THRESHOLD_MBPS} MiB/s)")
    return bench_mbps < RANDOM_READ_THRESHOLD_MBPS
def optimize_array_io(arr: np.ndarray, height: int, width: int, filename: str, hdu_index: int):
    """Apply app-wide I/O optimization policy to a 2D array. Returns (array, strategy)."""
    try:
        logger.info(
            f"[FITS I/O] (global) mode={IN_MEMORY_FITS_MODE}, promote_enabled={ENABLE_IN_MEMORY_FITS}, "
            f"pagecache_warmup={ENABLE_PAGECACHE_WARMUP}, max_mb={IN_MEMORY_FITS_MAX_MB}, "
            f"ram_fraction={IN_MEMORY_FITS_RAM_FRACTION}, threshold_mbps={RANDOM_READ_THRESHOLD_MBPS}"
        )
        if _is_memmap_backed(arr):
            required_bytes = int(height) * int(width) * arr.dtype.itemsize
            if _should_promote_global(arr, required_bytes):
                out = np.array(arr, copy=True)
                logger.info(f"[FITS I/O] (global) Promoted FITS slice to RAM (~{required_bytes/1e6:.1f} MB). file={filename} hdu={hdu_index}")
                return out, 'in_memory'
            if ENABLE_PAGECACHE_WARMUP:
                rows = int(height)
                step = max(1, int(PAGECACHE_WARMUP_CHUNK_ROWS))
                acc = 0.0
                for y in range(0, rows, step):
                    acc += float(np.sum(arr[y:y+step, :]))
                if not np.isfinite(acc):
                    pass
                logger.info(f"[FITS I/O] (global) Warmed OS page cache (sequential scan). file={filename} hdu={hdu_index}")
                return arr, 'memmap_warmcache'
            logger.info(f"[FITS I/O] (global) Using memmap directly. file={filename} hdu={hdu_index}")
            return arr, 'memmap'
        else:
            logger.info(f"[FITS I/O] (global) Data already in RAM (ndarray). file={filename} hdu={hdu_index}")
            return arr, 'already_in_memory'
    except Exception as e:
        logger.warning(f"[FITS I/O] (global) Optimization skipped: {e}")
        return arr, 'unknown'


# Tunable shape parameters
LOG_STRETCH_K = 9.0      # log curve strength (higher -> stronger compression near 0)
ASINH_BETA    = 5.0      # asinh curve strength
POWER_GAMMA   = 2.0      # power exponent (gamma)

def _norm_unit(val: float, min_v: float, max_v: float) -> float:
    # Linear normalize to [0,1] using UI min/max, robust to degenerate ranges
    if not (math.isfinite(val) and math.isfinite(min_v) and math.isfinite(max_v)) or min_v == max_v:
        return 0.5
    t = (val - min_v) / (max_v - min_v)
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return t

SCALING_FUNCTIONS_PY = {
    # Linear stays as normalized [0,1]
    'linear': lambda val, min_v, max_v: _norm_unit(val, min_v, max_v),

    # Log stretch on normalized t: y = log(1 + k t) / log(1 + k), no dependence on absolute units
    'logarithmic': lambda val, min_v, max_v: (
        math.log1p(LOG_STRETCH_K * _norm_unit(val, min_v, max_v)) / math.log1p(LOG_STRETCH_K)
    ),

    # Square-root stretch on normalized t
    'sqrt': lambda val, min_v, max_v: math.sqrt(_norm_unit(val, min_v, max_v)),

    # Power-law stretch on normalized t
    'power': lambda val, min_v, max_v: _norm_unit(val, min_v, max_v) ** POWER_GAMMA,

    # Asinh stretch on normalized t: y = asinh(beta t) / asinh(beta)
    'asinh': lambda val, min_v, max_v: (
        math.asinh(ASINH_BETA * _norm_unit(val, min_v, max_v)) / math.asinh(ASINH_BETA)
        if ASINH_BETA > 0 else _norm_unit(val, min_v, max_v)
    ),
}



# ==============================================================================
# --- END OF CONFIGURATION ---
# ==============================================================================
# Python implementations of Colormaps and Scaling functions
# Adapted from static/image-processing.js


COLOR_MAPS_PY = {
    'grayscale': lambda val: (val, val, val),

# Monochrome ramps
'blue':   lambda val: (0, 0, int(val)),
'red':    lambda val: (int(val), 0, 0),
'green':  lambda val: (0, int(val), 0),
'orange':  lambda val: (int(val), int(val * (165/255)), 0),   # 0 -> (0,0,0), 255 -> (255,165,0)
'yellow':  lambda val: (int(val), int(val), 0),               # 0 -> (0,0,0), 255 -> (255,255,0)
'cyan':    lambda val: (0, int(val), int(val)),               # 0 -> (0,0,0), 255 -> (0,255,255)
'magenta': lambda val: (int(val), 0, int(val)),      

    'viridis': lambda val: (
        # Red channel
        round(68 + (val / 255) * 4 * (33 - 68)) if val / 255 < 0.25 else
        round(33 + (val / 255 - 0.25) * 4 * (94 - 33)) if val / 255 < 0.5 else
        round(94 + (val / 255 - 0.5) * 4 * (190 - 94)) if val / 255 < 0.75 else
        round(190 + (val / 255 - 0.75) * 4 * (253 - 190)),

        # Green channel
        round(1 + (val / 255) * 4 * (144 - 1)) if val / 255 < 0.25 else
        round(144 + (val / 255 - 0.25) * 4 * (201 - 144)) if val / 255 < 0.5 else
        round(201 + (val / 255 - 0.5) * 4 * (222 - 201)) if val / 255 < 0.75 else
        round(222 + (val / 255 - 0.75) * 4 * (231 - 222)),

        # Blue channel
        round(84 + (val / 255) * 4 * (140 - 84)) if val / 255 < 0.25 else
        round(140 + (val / 255 - 0.25) * 4 * (120 - 140)) if val / 255 < 0.5 else
        round(120 + (val / 255 - 0.5) * 4 * (47 - 120)) if val / 255 < 0.75 else
        round(47 + (val / 255 - 0.75) * 4 * (37 - 47))
    ),

    'plasma': lambda val: (
        round(13 + (val / 255) * 4 * (126 - 13)) if val / 255 < 0.25 else
        round(126 + (val / 255 - 0.25) * 4 * (203 - 126)) if val / 255 < 0.5 else
        round(203 + (val / 255 - 0.5) * 4 * (248 - 203)) if val / 255 < 0.75 else
        round(248 + (val / 255 - 0.75) * 4 * (239 - 248)),

        round(8 + (val / 255) * 4 * (8 - 8)) if val / 255 < 0.25 else
        round(8 + (val / 255 - 0.25) * 4 * (65 - 8)) if val / 255 < 0.5 else
        round(65 + (val / 255 - 0.5) * 4 * (150 - 65)) if val / 255 < 0.75 else
        round(150 + (val / 255 - 0.75) * 4 * (204 - 150)),

        round(135 + (val / 255) * 4 * (161 - 135)) if val / 255 < 0.25 else
        round(161 + (val / 255 - 0.25) * 4 * (107 - 161)) if val / 255 < 0.5 else
        round(107 + (val / 255 - 0.5) * 4 * (58 - 107)) if val / 255 < 0.75 else
        round(58 + (val / 255 - 0.75) * 4 * (42 - 58))
    ),

    'inferno': lambda val: (
        round(0 + (val / 255) * 5 * 50) if val / 255 < 0.2 else
        round(50 + (val / 255 - 0.2) * 5 * (120 - 50)) if val / 255 < 0.4 else
        round(120 + (val / 255 - 0.4) * 5 * (187 - 120)) if val / 255 < 0.6 else
        round(187 + (val / 255 - 0.6) * 5 * (236 - 187)) if val / 255 < 0.8 else
        round(236 + (val / 255 - 0.8) * 5 * (251 - 236)),

        round(0 + (val / 255) * 5 * 10) if val / 255 < 0.2 else
        round(10 + (val / 255 - 0.2) * 5 * (28 - 10)) if val / 255 < 0.4 else
        round(28 + (val / 255 - 0.4) * 5 * (55 - 28)) if val / 255 < 0.6 else
        round(55 + (val / 255 - 0.6) * 5 * (104 - 55)) if val / 255 < 0.8 else
        round(104 + (val / 255 - 0.8) * 5 * (180 - 104)),

        round(4 + (val / 255) * 5 * 90) if val / 255 < 0.2 else
        round(94 + (val / 255 - 0.2) * 5 * (109 - 94)) if val / 255 < 0.4 else
        round(109 + (val / 255 - 0.4) * 5 * (84 - 109)) if val / 255 < 0.6 else
        round(84 + (val / 255 - 0.6) * 5 * (36 - 84)) if val / 255 < 0.8 else
        round(26 + (val / 255 - 0.8) * 5 * (26 - 26))
    ),
'spectral': lambda val: (
    (lambda t: (
        (
            # R channel
            round(158 + (t/0.25)       * (244 - 158)) if t < 0.25 else
            round(244 + ((t-0.25)/0.25)*(255 - 244)) if t < 0.50 else
            round(255 + ((t-0.50)/0.25)*(102 - 255)) if t < 0.75 else
            round(102 + ((t-0.75)/0.25)*(50  - 102)),

            # G channel
            round(1   + (t/0.25)       * (109 - 1))   if t < 0.25 else
            round(109 + ((t-0.25)/0.25)*(255 - 109)) if t < 0.50 else
            round(255 + ((t-0.50)/0.25)*(194 - 255)) if t < 0.75 else
            round(194 + ((t-0.75)/0.25)*(136 - 194)),

            # B channel
            round(66  + (t/0.25)       * (67  - 66))  if t < 0.25 else
            round(67  + ((t-0.25)/0.25)*(191 - 67))  if t < 0.50 else
            round(191 + ((t-0.50)/0.25)*(165 - 191)) if t < 0.75 else
            round(165 + ((t-0.75)/0.25)*(189 - 165))
        )
    ))(val/255)
),
'rdbu': lambda val: (
    (lambda t: (
        # Stops: red (178,24,43) -> white (247,247,247) -> blue (33,102,172)
        (
            # R
            round(178 + (t/0.5) * (247 - 178)) if t < 0.5 else round(247 + ((t - 0.5)/0.5) * (33 - 247)),
            # G
            round(24  + (t/0.5) * (247 - 24))  if t < 0.5 else round(247 + ((t - 0.5)/0.5) * (102 - 247)),
            # B
            round(43  + (t/0.5) * (247 - 43))  if t < 0.5 else round(247 + ((t - 0.5)/0.5) * (172 - 247))
        )
    ))(val/255)
),
    'cividis': lambda val: (
        round(0 + (val / 255) * 5 * 33) if val / 255 < 0.2 else
        round(33 + (val / 255 - 0.2) * 5 * (85 - 33)) if val / 255 < 0.4 else
        round(85 + (val / 255 - 0.4) * 5 * (123 - 85)) if val / 255 < 0.6 else
        round(123 + (val / 255 - 0.6) * 5 * (165 - 123)) if val / 255 < 0.8 else
        round(165 + (val / 255 - 0.8) * 5 * (217 - 165)),

        round(32 + (val / 255) * 5 * (61 - 32)) if val / 255 < 0.2 else
        round(61 + (val / 255 - 0.2) * 5 * (91 - 61)) if val / 255 < 0.4 else
        round(91 + (val / 255 - 0.4) * 5 * (122 - 91)) if val / 255 < 0.6 else
        round(122 + (val / 255 - 0.6) * 5 * (156 - 122)) if val / 255 < 0.8 else
        round(156 + (val / 255 - 0.8) * 5 * (213 - 156)),

        round(76 + (val / 255) * 5 * (107 - 76)) if val / 255 < 0.2 else
        round(107 + (val / 255 - 0.2) * 5 * (108 - 107)) if val / 255 < 0.4 else
        round(108 + (val / 255 - 0.4) * 5 * (119 - 108)) if val / 255 < 0.6 else
        round(119 + (val / 255 - 0.6) * 5 * (116 - 119)) if val / 255 < 0.8 else
        round(116 + (val / 255 - 0.8) * 5 * (122 - 116))
    ),

    'hot': lambda val: (
        round((val / 255) * 3 * 255) if val / 255 < 1/3 else 255,
        round((val / 255 - 1/3) * 3 * 255) if 1/3 <= val / 255 < 2/3 else (255 if val / 255 >= 2/3 else 0),
        round((val / 255 - 2/3) * 3 * 255) if val / 255 >= 2/3 else 0
    ),

 'cool': lambda val: (
    (lambda t: (
        round(255 - t/0.33 * 255) if t < 0.33 else
        round((t-0.33)/0.33 * 0) if t < 0.66 else
        round((t-0.66)/0.34 * 0),

        round(t/0.33 * 128) if t < 0.33 else
        round(128 + (t-0.33)/0.33 * (255 - 128)) if t < 0.66 else
        round(255),

        round(255) if t < 0.33 else
        round(255 - (t-0.33)/0.33 * (255 - 255)) if t < 0.66 else
        round(255 - (t-0.66)/0.34 * (255 - 128))
    ))(val/255)
),


  'rainbow': lambda val: (
    (lambda t: (
        round(255) if t < 0.2 else round(255) if t < 0.4 else
        round(255 - (t-0.4)/0.2 * 255) if t < 0.6 else
        round(0) if t < 0.8 else round((t-0.8)/0.2 * (148 - 0)),

        round(t/0.2 * 127) if t < 0.2 else
        round(127 + (t-0.2)/0.2 * (255 - 127)) if t < 0.4 else
        round(255 - (t-0.4)/0.2 * 255) if t < 0.6 else
        round(0) if t < 0.8 else 0,

        round(0) if t < 0.2 else
        round((t-0.2)/0.2 * 0) if t < 0.4 else
        round((t-0.4)/0.2 * 255) if t < 0.6 else
        round(255 - (t-0.6)/0.2 * 255) if t < 0.8 else
        round(255 - (t-0.8)/0.2 * (255 - 211))
    ))(val/255)
),

    'jet': lambda val: (
    (lambda t: (
        round(0 + (t/0.35) * (0 - 0)) if t < 0.35 else
        round(0 + ((t-0.35)/0.15) * (255 - 0)) if t < 0.5 else
        round(255 + ((t-0.5)/0.25) * (255 - 255)) if t < 0.75 else
        round(255 + ((t-0.75)/0.25) * (128 - 255)),
        
        round(0 + (t/0.35) * (255 - 0)) if t < 0.35 else
        round(255 + ((t-0.35)/0.15) * (255 - 255)) if t < 0.5 else
        round(255 + ((t-0.5)/0.25) * (0 - 255)) if t < 0.75 else
        round(0 + ((t-0.75)/0.25) * (0 - 0)),
        
        round(128 + (t/0.35) * (255 - 128)) if t < 0.35 else
        round(255 + ((t-0.35)/0.15) * (0 - 255)) if t < 0.5 else
        round(0 + ((t-0.5)/0.25) * (0 - 0)) if t < 0.75 else
        round(0 + ((t-0.75)/0.25) * (0 - 0))
    ))(val/255)
),

}

def resolve_color_map_key(name: Optional[str]) -> Optional[str]:
    """Return canonical COLOR_MAPS_PY key for the provided name (case-insensitive)."""
    if not name:
        return None
    candidate = name.strip()
    if not candidate:
        return None
    if candidate in COLOR_MAPS_PY:
        return candidate
    lowered = candidate.lower()
    for existing in COLOR_MAPS_PY.keys():
        if existing.lower() == lowered:
            return existing
    return None

_COLORCET_DATA_CANDIDATES = [
    Path.cwd() / 'static' / 'data' / 'colorcet_palettes.json',
    Path.cwd() / 'static' / 'colorcet_palettes.json',
    Path(__file__).resolve().parent / 'static' / 'data' / 'colorcet_palettes.json',
    Path(__file__).resolve().parent / 'static' / 'colorcet_palettes.json',
]
COLORCET_DATA_PATH = next((p for p in _COLORCET_DATA_CANDIDATES if p.exists()), _COLORCET_DATA_CANDIDATES[0])

def _build_palette_lookup(palette):
    def lookup(val):
        try:
            idx = int(val)
        except (TypeError, ValueError):
            idx = 0
        if idx < 0:
            idx = 0
        elif idx > 255:
            idx = 255
        return tuple(palette[idx])
    return lookup

try:
    if COLORCET_DATA_PATH.exists():
        with COLORCET_DATA_PATH.open('r', encoding='utf-8') as fh:
            _colorcet_data = json.load(fh)
        for name, palette in (_colorcet_data or {}).items():
            if not palette or name in COLOR_MAPS_PY:
                continue
            tuple_palette = [tuple(map(int, color)) for color in palette if isinstance(color, (list, tuple)) and len(color) == 3]
            if len(tuple_palette) != len(palette):
                continue
            COLOR_MAPS_PY[name] = _build_palette_lookup(tuple_palette)
    else:
        logger.warning('Colorcet palettes file not found in any of: %s', ', '.join(str(p) for p in _COLORCET_DATA_CANDIDATES))
except Exception as exc:
    logger.warning('Failed to load Colorcet palettes: %s', exc)



# Simple tile cache
class TileCache:
    def __init__(self, max_size=100):
        self.cache = {}
        self.max_size = max_size
        self.access_order = []
    
    def get(self, key):
        if key in self.cache:
            # Move to end (most recently used)
            self.access_order.remove(key)
            self.access_order.append(key)
            return self.cache[key]
        return None
    
    def put(self, key, value):
        if key in self.cache:
            # Update existing
            self.cache[key] = value
            self.access_order.remove(key)
            self.access_order.append(key)
        else:
            # Add new
            if len(self.cache) >= self.max_size:
                # Remove least recently used
                lru_key = self.access_order.pop(0)
                del self.cache[lru_key]
            
            self.cache[key] = value
            self.access_order.append(key)
    
    def clear(self):
        self.cache.clear()
        self.access_order.clear()

# Global tile cache and active generators
tile_cache = TileCache(max_size=TILE_CACHE_MAX_SIZE)
active_tile_generators = {}

def _open_rgb_normalize_token(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def _open_rgb_prepare_filter_text(value: str) -> str:
    text = str(value or "")
    text = re.sub(r"(?i)(^|[-_,/\s])_?ha[-_]?img(?=$|[-_,/\s])", r"\1ha", text)
    text = re.sub(r"(?i)(^|[-_,/\s])h[-_]?alpha(?=$|[-_,/\s])", r"\1halpha", text)
    return text


def _open_rgb_galaxy_variants(galaxy: str) -> list[str]:
    base = _open_rgb_normalize_token(galaxy)
    variants = [base] if base else []
    match = re.fullmatch(r"ngc0+(\d+)", base)
    if match:
        short = f"ngc{match.group(1)}"
        variants.append(short)
        variants.extend([f"{short}c", f"{short}e", f"{short}mosaic"])
    match = re.fullmatch(r"ngc(\d{1,3})", base)
    if match:
        short = f"ngc{int(match.group(1))}"
        padded = f"ngc{int(match.group(1)):04d}"
        variants.extend([padded, f"{short}c", f"{short}e", f"{short}mosaic"])
    match = re.fullmatch(r"ngc(\d+)", base)
    if match:
        variants.extend([f"{base}n", f"{base}s", f"{base}mosaic"])
    return list(dict.fromkeys(v for v in variants if v))


def _open_rgb_filter_lookup() -> dict[str, str]:
    lookup: dict[str, str] = {}
    for canonical, aliases in RGB_OPEN_FILTER_ALIASES.items():
        for alias in aliases + [canonical]:
            key = _open_rgb_normalize_token(alias)
            if key:
                lookup[key] = canonical
    return lookup


def _parse_open_rgb_filters(value: str) -> list[str]:
    lookup = _open_rgb_filter_lookup()
    filters: list[str] = []
    for token in re.split(r"[-,/_\s]+", _open_rgb_prepare_filter_text(value).strip()):
        key = _open_rgb_normalize_token(token)
        if not key:
            continue
        canonical = lookup.get(key)
        if canonical and canonical not in filters:
            filters.append(canonical)
    return filters


def _parse_open_rgb_spec(spec: str, galaxy: str | None, filters: str | None) -> tuple[str, list[str]]:
    if galaxy and filters:
        return str(galaxy).strip(), _parse_open_rgb_filters(filters)

    text = _open_rgb_prepare_filter_text(str(spec or "").strip().strip(".").replace("\\", "/"))
    if "/" in text and not filters:
        parts = [p.strip() for p in text.split("/") if p.strip()]
        if len(parts) >= 2:
            return parts[0], _parse_open_rgb_filters("-".join(parts[1:]))

    text = re.sub(r"^(hst|jwst|hst-jwst|jwst-hst)?[-_\s]*rgb[-_\s]+", "", text, flags=re.IGNORECASE)
    tokens = [t for t in re.split(r"[-,\s]+", text) if t]
    lookup = _open_rgb_filter_lookup()
    filter_tokens: list[str] = []
    while tokens:
        key = _open_rgb_normalize_token(tokens[-1])
        canonical = lookup.get(key)
        if not canonical:
            break
        if canonical not in filter_tokens:
            filter_tokens.insert(0, canonical)
        tokens.pop()
    parsed_galaxy = str(galaxy or " ".join(tokens)).strip(" -_")
    return parsed_galaxy, filter_tokens


def _open_rgb_filter_group(filter_name: str) -> str:
    if filter_name == 'HA':
        return "HST"
    if filter_name in RGB_OPEN_HST_FILTERS or filter_name in ('F435W',):
        return "HST"
    if filter_name in RGB_OPEN_JWST_FILTERS:
        return "JWST"
    if filter_name in RGB_OPEN_ALMA_FILTERS:
        return "ALMA"
    return "RGB"


def _open_rgb_filter_file_keys(filter_name: str) -> list[str]:
    keys: list[str] = []
    for alias in RGB_OPEN_FILTER_ALIASES.get(filter_name, [filter_name]):
        key = _open_rgb_normalize_token(alias)
        # Keep filename matching strict. Broad aliases like "u", "v", "i", or "b"
        # can match unrelated products such as masks or "simple" FITS files.
        if key and (re.fullmatch(r"f\d+[a-z]+", key) or len(key) >= 4):
            keys.append(key)
    return list(dict.fromkeys(keys))


_OPEN_RGB_FILE_INDEX_TTL_SECONDS = float(os.getenv("OPEN_RGB_FILE_INDEX_TTL_SECONDS", "60"))
_open_rgb_file_index_lock = threading.RLock()
_open_rgb_file_index_cache: dict[str, object] = {"built_at": 0.0, "files": []}


def _open_rgb_iter_fits_files():
    base_dir = Path(FILES_DIRECTORY)
    stack = [base_dir]
    seen_dirs = set()
    while stack:
        scan_dir = stack.pop()
        try:
            stat = scan_dir.stat()
            dir_key = (getattr(stat, "st_dev", None), getattr(stat, "st_ino", None))
            if dir_key in seen_dirs:
                continue
            seen_dirs.add(dir_key)
        except Exception:
            pass

        try:
            children = list(scan_dir.iterdir())
        except Exception:
            continue

        for entry in children:
            try:
                if any(part.startswith(".") for part in entry.relative_to(base_dir).parts):
                    continue
            except Exception:
                continue

            try:
                if entry.is_dir():
                    stack.append(entry)
                    continue
            except Exception:
                pass

            try:
                if entry.is_file() and entry.name.lower().endswith((".fits", ".fit", ".fits.gz")):
                    yield entry
            except Exception:
                continue


def _open_rgb_file_index(force_refresh: bool = False) -> list[dict[str, str]]:
    now = time.time()
    with _open_rgb_file_index_lock:
        cached_files = _open_rgb_file_index_cache.get("files")
        built_at = float(_open_rgb_file_index_cache.get("built_at") or 0.0)
        if (
            not force_refresh
            and isinstance(cached_files, list)
            and cached_files
            and (now - built_at) < _OPEN_RGB_FILE_INDEX_TTL_SECONDS
        ):
            return cached_files

        base_dir = Path(FILES_DIRECTORY)
        indexed: list[dict[str, str]] = []
        for path in _open_rgb_iter_fits_files():
            try:
                rel = path.relative_to(base_dir).as_posix()
            except Exception:
                continue
            indexed.append({
                "rel": rel,
                "rel_lower": rel.lower(),
                "name_norm": _open_rgb_normalize_token(path.name),
                "rel_norm": _open_rgb_normalize_token(rel),
            })

        _open_rgb_file_index_cache["built_at"] = now
        _open_rgb_file_index_cache["files"] = indexed
        return indexed


def _open_rgb_title(galaxy: str, filters: list[str]) -> str:
    groups = {_open_rgb_filter_group(f) for f in filters}
    if "HA" in filters and groups == {"HST"}:
        prefix = "HST-Halpha-RGB"
    elif groups == {"HST"}:
        prefix = "HST-RGB"
    elif groups == {"JWST"}:
        prefix = "JWST-RGB"
    elif "HST" in groups and "JWST" in groups:
        prefix = "HST-JWST-RGB"
    elif "JWST" in groups and "ALMA" in groups:
        prefix = "JWST-ALMA-RGB"
    elif "HST" in groups and "ALMA" in groups:
        prefix = "HST-ALMA-RGB"
    else:
        prefix = "RGB"
    clean_galaxy = re.sub(r"\s+", "-", str(galaxy or "").strip()) or RGB_DEFAULT_GALAXY_NAME
    return f"{prefix}-{clean_galaxy}"


def _open_rgb_find_file(galaxy: str, filter_name: str) -> str | None:
    galaxy_keys = _open_rgb_galaxy_variants(galaxy)
    filter_keys = _open_rgb_filter_file_keys(filter_name)
    if not galaxy_keys or not filter_keys:
        return None

    candidates: list[tuple[int, str]] = []
    for rec in _open_rgb_file_index():
        rel = str(rec.get("rel") or "")
        rel_lower = str(rec.get("rel_lower") or "")
        if any(token in rel_lower for token in ("mask", "segmentation", "segments", "nebulae")):
            continue
        haystack = str(rec.get("name_norm") or "")
        rel_haystack = str(rec.get("rel_norm") or "")
        if not any(g in rel_haystack for g in galaxy_keys):
            continue
        filter_in_filename = any(f in haystack for f in filter_keys)
        filter_in_path = any(f in rel_haystack for f in filter_keys)
        if not filter_in_filename and not filter_in_path:
            continue
        score = 0
        if any(g in haystack for g in galaxy_keys):
            score -= 20
        if filter_in_filename:
            score -= 10
        if "/uploads/" in f"/{rel.lower()}":
            score += 30
        score += len(rel)
        candidates.append((score, rel))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1].lower()))
    return candidates[0][1]


_GALAXY_FILTER_SKIP_TOKENS = ("segmentation", "segments", "nebulae", "psf", "ratio", "ebv")
_GALAXY_FILTER_LETTER_BANDS = {
    "u": "F336W",
    "b": "F438W",
    "v": "F555W",
    "i": "F814W",
    "ha": "HA",
    "halpha": "HA",
}
_GALAXY_FILTER_KEY_PAIRS: list[tuple[str, str]] | None = None


def _galaxy_filter_key_pairs() -> list[tuple[str, str]]:
    global _GALAXY_FILTER_KEY_PAIRS
    if _GALAXY_FILTER_KEY_PAIRS is not None:
        return _GALAXY_FILTER_KEY_PAIRS
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for canonical in RGB_OPEN_FILTER_ALIASES:
        for key in _open_rgb_filter_file_keys(canonical):
            item = (key, canonical)
            if item in seen:
                continue
            seen.add(item)
            pairs.append(item)
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    _GALAXY_FILTER_KEY_PAIRS = pairs
    return pairs


def _galaxy_token_from_text(text: str) -> str | None:
    raw = str(text or "").lower()
    if not raw.strip():
        return None
    # Keep separators. Stripping them first turns ngc0628_12m into ngc062812.
    for pattern in (r"ngc[\s-]*\d+", r"ic[\s-]*\d+", r"ugc[\s-]*\d+", r"eso[\s-]*\d+", r"(?<![a-z0-9])m\d{2,3}(?!\d)"):
        match = re.search(pattern, raw)
        if match:
            return re.sub(r"[^a-z0-9]", "", match.group(0))
    compact = _open_rgb_normalize_token(raw)
    if re.fullmatch(r"\d{3,4}", compact):
        return f"ngc{int(compact)}"
    return None


def _galaxy_from_relpath(rel: str) -> str | None:
    parts = [part for part in str(rel or "").replace("\\", "/").split("/") if part]
    if not parts:
        return None
    for part in (parts[-1], *reversed(parts[:-1])):
        galaxy = _name_galaxy_token(part) or _galaxy_token_from_text(part)
        if galaxy:
            return galaxy
    return None


def _normalize_files_relpath(filepath: str) -> str:
    text = str(filepath or "").replace("\\", "/").strip()
    if not text:
        return ""
    base = Path(FILES_DIRECTORY).as_posix().rstrip("/")
    if text.startswith(base + "/"):
        text = text[len(base) + 1:]
    return text.lstrip("/")


def _canonical_for_filter_token(token: str) -> str | None:
    norm = _open_rgb_normalize_token(token)
    if not norm:
        return None
    hits = [canonical for key, canonical in _galaxy_filter_key_pairs() if key == norm]
    if hits:
        upper = norm.upper()
        for canonical in hits:
            if str(canonical).upper() == upper:
                return canonical
        return hits[-1]
    letter = _GALAXY_FILTER_LETTER_BANDS.get(str(token or "").lower())
    if letter:
        return letter
    if re.fullmatch(r"f\d{3,4}(?:w|m|n|lp)?", norm) or re.fullmatch(r"f\d{3,4}", norm):
        return norm.upper()
    # AstroSat UVIT NUV bands: N219M, N242W, N245M, N263M, N274W, N279N.
    if re.fullmatch(r"n\d{3}(?:w|m|n)?", norm):
        return norm.upper()
    return None


def _filters_in_filename(filename: str) -> list[str]:
    tokens = [token for token in re.split(r"[^A-Za-z0-9]+", str(filename or "")) if token]
    if tokens and tokens[-1].lower() == "fits":
        tokens = tokens[:-1]
    while tokens and tokens[-1].isdigit():
        tokens = tokens[:-1]
    found: list[str] = []
    for index, token in enumerate(tokens):
        # A lone "I" in NGC_4254_I_6CM is not the I band. Only a final _i/_u/_b/_v is.
        if len(token) == 1 and token.lower() in _GALAXY_FILTER_LETTER_BANDS and index != len(tokens) - 1:
            continue
        canonical = _canonical_for_filter_token(token)
        if canonical and canonical not in found:
            found.append(canonical)
    return found


def _filter_sort_wavelength(filter_name: str) -> float:
    known = RGB_OPEN_FILTER_WAVELENGTHS.get(filter_name)
    if known is not None:
        return float(known)
    match = re.search(r"(\d{3,4})", str(filter_name or ""))
    if not match:
        return 9999.0
    digits = int(match.group(1))
    if digits >= 1000 or str(filter_name or "").upper().endswith("N") or 100 <= digits <= 500:
        return digits / 100.0
    return digits / 1000.0


def _trailing_ngc_number(text: str) -> str | None:
    """NGC number written at the end of a name, as in 0sigma_thermal_4254.fits."""
    tokens = [token for token in re.split(r"[^A-Za-z0-9]+", str(text or "")) if token]
    if tokens and tokens[-1].lower() == "fits":
        tokens = tokens[:-1]
    if len(tokens) >= 2 and re.fullmatch(r"\d{1,2}", tokens[-1]) and re.fullmatch(r"\d{3,4}", tokens[-2]):
        tokens = tokens[:-1]
    if not tokens or not re.fullmatch(r"\d{3,4}", tokens[-1]):
        return None
    return f"ngc{int(tokens[-1])}"


def _name_galaxy_token(filename: str) -> str | None:
    """Galaxy id from a filename. Underscores count, so NGC_3627 is NGC 3627."""
    text = str(filename or "").replace("_", " ")
    return _galaxy_token_from_text(text) or _trailing_ngc_number(filename)


def _rel_matches_galaxy(rec_rel: str, rel_norm: str, galaxy: str, galaxy_keys: list[str]) -> bool:
    """True when this file is the open galaxy, in any folder under files/."""
    keys = {key for key in galaxy_keys if key}
    name = Path(str(rec_rel or "")).name
    named = _name_galaxy_token(name)
    if named and _open_rgb_normalize_token(named) not in keys:
        return False
    if any(key and key in _open_rgb_normalize_token(name) for key in keys):
        return True
    if any(key and key in rel_norm for key in keys) and not named:
        return True
    match = re.fullmatch(r"ngc(\d+)", _open_rgb_normalize_token(galaxy) or "")
    number = str(int(match.group(1))) if match else ""
    padded = f"{int(number):04d}" if number else ""
    parts = [part for part in str(rec_rel or "").replace("\\", "/").split("/") if part]
    # A bare catalog number in the filename, or a folder named for this galaxy.
    for index, part in enumerate(parts):
        bits = [bit.lower() for bit in re.split(r"[^A-Za-z0-9]+", part) if bit]
        if number and (number in bits or padded in bits):
            if index == len(parts) - 1 or _name_galaxy_token(part):
                return True
        if index < len(parts) - 1:
            folder_galaxy = _galaxy_token_from_text(part)
            if folder_galaxy and _open_rgb_normalize_token(folder_galaxy) in keys and not named:
                return True
    return False


def _other_file_label(filename: str) -> str:
    """Short caption for a galaxy file that has no recognized filter name."""
    stem = Path(str(filename or "")).stem
    text = re.sub(r"(?i)(?:ngc|ic|ugc|eso)[_\s-]*\d+", " ", stem)
    text = re.sub(r"\(\d+\)", " ", text)
    text = re.sub(r"[_\s]+", " ", text).strip(" -_")
    return text or stem


def _maps_product_label(filename: str) -> str | None:
    """Short rail label for a DAP/MAPS product such as NGC5248-0.61asec_MAPS.fits."""
    name = Path(str(filename or "")).name
    if not re.search(r"(^|[^A-Za-z0-9])maps($|[^A-Za-z0-9])", name, re.IGNORECASE):
        return None
    scale = re.search(r"(\d+(?:\.\d+)?)asec", name, re.IGNORECASE)
    if scale:
        return f"{scale.group(1)}″"
    return "MAPS"


def _galaxy_filter_siblings(filepath: str) -> dict:
    rel = _normalize_files_relpath(filepath)
    galaxy = _galaxy_from_relpath(rel)
    current_filters = _filters_in_filename(Path(rel).name)
    empty = {"galaxy": galaxy or "", "current": rel, "filters": []}
    if not galaxy:
        return empty

    galaxy_keys = _open_rgb_galaxy_variants(galaxy)
    best: dict[str, tuple] = {}
    for rec in _open_rgb_file_index():
        rec_rel = str(rec.get("rel") or "")
        rel_lower = str(rec.get("rel_lower") or "")
        if any(token in rel_lower for token in _GALAXY_FILTER_SKIP_TOKENS):
            continue
        rel_norm = str(rec.get("rel_norm") or "")
        name_norm = str(rec.get("name_norm") or "")
        if not any(key and key in rel_norm for key in galaxy_keys):
            continue
        filters = _filters_in_filename(Path(rec_rel).name)
        maps_label = _maps_product_label(Path(rec_rel).name)
        name_lower = Path(rec_rel).name.lower()
        corrected = ("bkg" in name_lower) or ("subtract" in name_lower)
        if maps_label:
            filter_name = maps_label
            slot = f"maps:{rec_rel}"
        elif len(filters) != 1:
            continue
        else:
            filter_name = filters[0]
            # Keep a background-subtracted product beside the plain filter of the same name.
            slot = f"{filter_name}:corr:{rec_rel}" if corrected else filter_name
        score = len(rec_rel)
        if any(key and key in name_norm for key in galaxy_keys):
            score -= 40
        if any(token in name_norm for token in ("i2d", "anchor", "drz", "sci")):
            score -= 12
        if "/uploads/" in f"/{rel_lower}":
            score += 30
        previous = best.get(slot)
        if previous is None or score < previous[0]:
            best[slot] = (score, rec_rel, filter_name)

    if rel:
        current_maps = _maps_product_label(Path(rel).name)
        if current_maps:
            best[f"maps:{rel}"] = (-1000, rel, current_maps)
        elif len(current_filters) == 1:
            current_name = Path(rel).name.lower()
            current_corrected = ("bkg" in current_name) or ("subtract" in current_name)
            current_slot = f"{current_filters[0]}:corr:{rel}" if current_corrected else current_filters[0]
            best[current_slot] = (-1000, rel, current_filters[0])

    entries = []
    for _score, rec_rel, filter_name in best.values():
        entries.append({
            "filter": filter_name,
            "label": filter_name,
            "filepath": rec_rel,
            "wavelength": _filter_sort_wavelength(filter_name),
            "current": rec_rel == rel,
        })
    current_is_other = bool(rel) and not _maps_product_label(Path(rel).name) and len(current_filters) != 1
    if rel and not current_is_other and not any(entry["current"] for entry in entries):
        label = "+".join(current_filters) if current_filters else Path(rel).stem
        entries.append({
            "filter": label,
            "label": label,
            "filepath": rel,
            "wavelength": _filter_sort_wavelength(current_filters[0]) if len(current_filters) == 1 else 5000.0,
            "current": True,
        })
    entries.sort(key=lambda entry: (float(entry["wavelength"]), str(entry["label"]).lower(), str(entry["filepath"]).lower()))

    # Unlabeled files for this galaxy, from any folder, plus extra copies of a
    # filter that did not win the rail slot (broad and strict CO maps, for example).
    # Masks and similar products stay excluded.
    shown = {str(entry["filepath"]) for entry in entries}
    others = []
    for rec in _open_rgb_file_index():
        rec_rel = str(rec.get("rel") or "")
        if not rec_rel or rec_rel in shown:
            continue
        rel_lower = str(rec.get("rel_lower") or "")
        if any(token in rel_lower for token in _GALAXY_FILTER_SKIP_TOKENS):
            continue
        rel_norm = str(rec.get("rel_norm") or "")
        if not _rel_matches_galaxy(rec_rel, rel_norm, galaxy, galaxy_keys):
            continue
        if _maps_product_label(Path(rec_rel).name):
            continue
        others.append({
            "filter": "",
            "label": _other_file_label(Path(rec_rel).name),
            "filepath": rec_rel,
            "wavelength": 10000.0,
            "current": rec_rel == rel,
            "other": True,
        })
    others.sort(key=lambda entry: (str(entry["label"]).lower(), str(entry["filepath"]).lower()))
    return {"galaxy": galaxy, "current": rel, "filters": entries, "others": others}


def _open_rgb_resolve_channel_files(parsed_galaxy: str, parsed_filters: list[str]) -> tuple[list[dict[str, str]], list[str]]:
    channel_files: list[dict[str, str]] = []
    missing: list[str] = []
    for channel, filter_name in _open_rgb_channel_plan(parsed_filters):
        filepath = _open_rgb_find_file(parsed_galaxy, filter_name)
        if not filepath:
            missing.append(filter_name)
            continue
        channel_files.append({
            "channel": channel,
            "filter": filter_name,
            "filepath": filepath,
        })
    return channel_files, missing


def _open_rgb_channel_plan(filters: list[str]) -> list[tuple[str, str]]:
    ordered = sorted(
        filters,
        key=lambda name: RGB_OPEN_FILTER_WAVELENGTHS.get(name, 999.0)
    )
    if 'HA' in ordered and len(ordered) >= 4:
        ordered = [name for name in ordered if name != 'HA'] + ['HA']
    count = len(ordered)
    channels_by_count = {
        1: ['r'],
        2: ['g', 'r'],
        3: ['b', 'g', 'r'],
        4: ['b', 'g', 'r', 'c4'],
        5: ['b', 'g', 'r', 'c4', 'c5'],
    }
    channels = channels_by_count.get(count)
    if not channels:
        raise HTTPException(status_code=400, detail="open-rgb supports 1 to 5 filters")
    return list(zip(channels, ordered))


def _open_rgb_available_examples(include_availability: bool = False) -> dict[str, dict]:
    available: dict[str, dict] = {}
    for key, config in RGB_OPEN_EXAMPLE_SETS.items():
        filters = list(config.get("filters") or [])
        galaxies = [str(galaxy) for galaxy in config.get("candidates") or []]
        available_galaxies = []
        missing: dict[str, list[str]] = {}
        if include_availability:
            for galaxy in galaxies:
                missing_filters = [
                    filter_name
                    for filter_name in filters
                    if not _open_rgb_find_file(galaxy, str(filter_name))
                ]
                if missing_filters:
                    missing[galaxy] = missing_filters
                    continue
                available_galaxies.append(galaxy)
        available[key] = {
            "label": config.get("label", key.upper()),
            "filters": "-".join(str(f).lower() for f in filters),
            "description": config.get("description", ""),
            "galaxies": galaxies,
            "available_galaxies": available_galaxies,
            "missing": missing,
        }
    return available


# FastAPI app
app = FastAPI()
# Mount settings router (profiles API)
app.include_router(settings_router)

# (Session start endpoint is defined later; using the unified one below)

# (Cookie-based auto-session removed to honor per-tab session requirement)

import time, secrets, threading
from dataclasses import dataclass, field
from typing import Any, Dict, Optional
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi.responses import JSONResponse

SESSION_HEADER_NAME = "X-Session-ID"
SESSION_PARAM_NAME = "sid"

@dataclass
class SessionContext:
    session_id: str
    data: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=lambda: time.time())
    last_seen: float = field(default_factory=lambda: time.time())

class SessionManager:
    def __init__(self, idle_ttl_seconds: int = 3600, absolute_ttl_seconds: int = 86400):
        self.idle_ttl_seconds = idle_ttl_seconds
        self.absolute_ttl_seconds = absolute_ttl_seconds
        self._sessions: Dict[str, SessionContext] = {}
        self._lock = threading.RLock()

    def create_session(self) -> str:
        session_id = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[session_id] = SessionContext(session_id=session_id)
        return session_id

    def get(self, session_id: Optional[str]) -> Optional[SessionContext]:
        if not session_id:
            return None
        now = time.time()
        with self._lock:
            ctx = self._sessions.get(session_id)
            if not ctx:
                return None
            if (now - ctx.last_seen) > self.idle_ttl_seconds or (now - ctx.created_at) > self.absolute_ttl_seconds:
                self._sessions.pop(session_id, None)
                return None
            return ctx

    def touch(self, session_id: str) -> None:
        with self._lock:
            ctx = self._sessions.get(session_id)
            if ctx:
                ctx.last_seen = time.time()

    def cleanup_expired_sessions(self) -> int:
        now = time.time()
        removed = 0
        with self._lock:
            for sid in list(self._sessions.keys()):
                ctx = self._sessions.get(sid)
                if not ctx:
                    continue
                if (now - ctx.last_seen) > self.idle_ttl_seconds or (now - ctx.created_at) > self.absolute_ttl_seconds:
                    self._sessions.pop(sid, None)
                    removed += 1
        return removed

session_manager = SessionManager()

def start_session_reaper_thread(interval_seconds: int = 60) -> threading.Thread:
    def _reaper() -> None:
        while True:
            try:
                session_manager.cleanup_expired_sessions()
            except Exception:
                pass
            time.sleep(interval_seconds)
    t = threading.Thread(target=_reaper, daemon=True)
    t.start()
    return t

class PerSessionMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, allow_paths: set[str] | None = None):
        super().__init__(app)
        self.allow_paths = allow_paths or set()

    async def dispatch(self, request, call_next):
        path = request.url.path
        # Always allow CORS preflight
        if request.method == "OPTIONS":
            return await call_next(request)

        # Allow pretty "open file" routes without requiring a session.
        # These routes only redirect to "/" and the frontend will bootstrap a session via /session/start.
        if path.startswith("/open/") or path.startswith("/imager/") or path == "/open-rgb" or path.startswith("/open-rgb/"):
            return await call_next(request)

        # Allow file-browser search helper routes without requiring a session.
        # These routes only redirect to "/" and the frontend will bootstrap a session via /session/start.
        if path == "/search" or path.startswith("/search/") or path == "/open-files-search":
            return await call_next(request)

        # Allow exact allow-listed paths
        if path in self.allow_paths:
            # Try to attach a session context if provided; otherwise create a transient one
            sid = request.headers.get(SESSION_HEADER_NAME) or request.query_params.get(SESSION_PARAM_NAME)
            ctx = session_manager.get(sid) if sid else None
            if ctx is None:
                try:
                    sid = session_manager.create_session()
                    ctx = session_manager.get(sid)
                except Exception:
                    ctx = None
            if ctx is not None:
                request.state.session = ctx
                session_manager.touch(ctx.session_id)
            return await call_next(request)

        # Allow static and image assets (needed before JS can attach session headers)
        try:
            static_prefix = f"/{STATIC_URL_PATH}/"
        except Exception:
            static_prefix = "/static/"
        try:
            images_prefix = f"/{IMAGE_DIR}/"
        except Exception:
            images_prefix = "/images/"

        if path.startswith(static_prefix) or path.startswith(images_prefix):
            return await call_next(request)

        # Allow common docs endpoints
        if path in {"/openapi.json", "/docs", "/redoc"}:
            return await call_next(request)

        sid = request.headers.get(SESSION_HEADER_NAME) or request.query_params.get(SESSION_PARAM_NAME)
        if not sid:
            return JSONResponse(status_code=401, content={"error": "Missing session"})

        ctx = session_manager.get(sid)
        if ctx is None:
            return JSONResponse(status_code=401, content={"error": "Invalid or expired session"})

        request.state.session = ctx
        session_manager.touch(sid)
        return await call_next(request)

# Add this right after app = FastAPI()
app.add_middleware(PerSessionMiddleware, allow_paths={
    "/", 
    "/favicon.ico", 
    "/features.html",
    "/search",
    "/open-files-search",
    "/session/start",
    "/mast/resolve",
    "/mast/search",
    "/mast/products",
    "/proxy-download/",
    "/ned-proxy/",
    "/list-catalogs/",
    "/list-files-for-frontend/",
    "/fits-tile-info/",
    "/fits-histogram/",
    "/settings/effective",
    "/settings/schema",
    "/settings/defaults",
    "/settings/me",
    "/settings/profiles",
    "/api/open-rgb-options",
})

# Serve simple static HTML pages from repo root (no session required).
@app.get("/features.html", include_in_schema=False)
async def features_page():
    # In source checkouts this lives next to main.py; packaged launchers may
    # expose it from the prepared runtime directory instead.
    target = Path.cwd() / "features.html"
    if not target.exists():
        target = Path(__file__).resolve().parent / "features.html"
    if not target.exists():
        raise HTTPException(status_code=404, detail="features.html not found")
    # Disable caching so edits show immediately during development.
    return FileResponse(path=str(target), media_type="text/html", headers={"Cache-Control": "no-store"})
@app.get("/session/start")
async def start_session():
    # Create a fresh session and immediately resolve effective settings
    sid = session_manager.create_session()
    # Preload effective settings to ensure runtime is updated for this session
    try:
        class _ReqObj:
            def __init__(self, sid):
                from types import SimpleNamespace as _SN
                self.headers = {"X-Session-ID": sid}
                self.query_params = {}
                self.state = _SN(session=session_manager.get(sid))
        from settings_api import _apply_effective_to_runtime as _apply_eff, _load_store as _load_st, _compute_effective_settings_for_session as _comp
        _apply_eff(_ReqObj(sid))
    except Exception:
        pass
    return {"session_id": sid}

app.include_router(coding.router, prefix="/coding", tags=["coding"])
if ADMIN_MODE:
    app.include_router(local_coding_router, prefix="/local-coding", tags=["local-coding"])
else:
    @app.api_route("/local-coding", methods=["GET","POST","PUT","DELETE","PATCH"])
    async def _local_coding_block_root():
        return JSONResponse(status_code=403, content={"error": "Local coding is disabled (admin mode required)"})

    @app.api_route("/local-coding/{rest:path}", methods=["GET","POST","PUT","DELETE","PATCH"])
    async def _local_coding_block_all(rest: str):
        return JSONResponse(status_code=403, content={"error": "Local coding is disabled (admin mode required)"})
# Mount settings API
app.include_router(settings_router)
# Mount static files directory
app.mount("/"+STATIC_URL_PATH, StaticFiles(directory=STATIC_DIRECTORY), name=STATIC_URL_PATH)
app.mount("/"+IMAGE_DIR, StaticFiles(directory=IMAGE_DIR), name=IMAGE_DIR)

# Create a catalogs directory if it doesn't exist
catalogs_dir = Path(CATALOGS_DIRECTORY)  # Updated
catalogs_dir.mkdir(exist_ok=True)

# --- Catalog Column Mapping --- 
# Path to store mappings
catalog_mapping_file = Path(CATALOG_MAPPINGS_FILE)  # Updated
# Dictionary to hold mappings in memory
catalog_column_mappings = {}

# Load existing mappings at startup
def load_mappings():
    global catalog_column_mappings
    if catalog_mapping_file.exists():
        try:
            with open(catalog_mapping_file, 'r') as f:
                catalog_column_mappings = json.load(f)
            print(f"Loaded column mappings from {catalog_mapping_file}")
        except Exception as e:
            print(f"Error loading column mappings: {e}. Starting with empty mappings.")
            catalog_column_mappings = {}
    else:
        catalog_column_mappings = {}

# Save mappings to file
def save_mappings():
    try:
        with open(catalog_mapping_file, 'w') as f:
            json.dump(catalog_column_mappings, f, indent=4)
    except Exception as e:
        print(f"Error saving column mappings: {e}")

# Load mappings when the app starts
load_mappings()
# --- End Catalog Column Mapping ---

# Global variable to store loaded catalog data
loaded_catalogs = {}
# Admin-only endpoint to erase uploads directory contents
@app.post("/admin/erase-uploads")
async def admin_erase_uploads(request: Request):
    main = sys.modules.get("main")
    is_admin = bool(getattr(main, "ADMIN_MODE", False)) if main else False
    if not is_admin:
        return JSONResponse(status_code=403, content={"error": "Admin mode required"})
    try:
        upload_dirs = [Path(UPLOADS_DIRECTORY), Path(FILES_DIRECTORY) / "regions"]
        for uploads_dir in upload_dirs:
            if uploads_dir.exists() and uploads_dir.is_dir():
                for p in uploads_dir.iterdir():
                    try:
                        if p.is_file() or p.is_symlink():
                            p.unlink()
                        elif p.is_dir():
                            shutil.rmtree(p)
                    except Exception:
                        continue
        return JSONResponse({"ok": True})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@app.get("/log")
async def get_app_log(request: Request, lines: int = 1000):
    try:
        log_path = Path("neloura.log")
        if not log_path.exists() or not log_path.is_file():
            return PlainTextResponse("No log file found.")
        try:
            # Read last N lines (simple approach)
            with log_path.open("r", encoding="utf-8", errors="ignore") as f:
                data = f.read()
            all_lines = data.splitlines()
            tail = all_lines[-max(1, int(lines)):] if all_lines else []
            content = "\n".join(tail)
            return PlainTextResponse(content)
        except Exception as e:
            return PlainTextResponse(f"Failed to read log: {e}", status_code=500)
    except Exception as e:
        return PlainTextResponse(f"Unexpected error: {e}", status_code=500)


# Cache for catalog data to avoid re-reading files
catalog_cache = {}

# Serve static HTML page for OpenSeadragon
@app.get("/open/{filepath:path}")
@app.get("/imager/{filepath:path}")  # backward-compatible alias
async def open_fits_viewer(filepath: str, request: Request, hdu: int | None = Query(default=None)):
    """
    Pretty route for opening a FITS directly in the viewer.

    Example:
      /open/PHANGS-JWST/ngc4254_miri_lv3_f2100w_i2d_anchor.fits?hdu=1

    Redirects to the canonical query-param form used by the frontend:
      /?file=<...>&hdu=<...>
    """
    # Basic traversal protection; actual file access is still validated by /load-file and other endpoints.
    safe = (filepath or "").replace("\\", "/").lstrip("/")
    if not safe or "\x00" in safe:
        raise HTTPException(status_code=400, detail="Invalid filepath")
    parts = [p for p in safe.split("/") if p]
    if any(p == ".." for p in parts):
        raise HTTPException(status_code=400, detail="Invalid filepath")

    # Preserve query params (catalog overlay, panes, etc), but always override `file`
    # and normalize/validate `hdu` if provided.
    params: dict[str, str] = {}
    try:
        for k, v in request.query_params.multi_items():
            if not k:
                continue
            # Don't carry through any pre-existing file; we set it explicitly.
            if k == "file":
                continue
            # hdu comes from the function argument (validated below)
            if k == "hdu":
                continue
            params[str(k)] = str(v)
    except Exception:
        params = {}

    params["file"] = safe
    if hdu is not None:
        try:
            params["hdu"] = str(int(hdu))
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid hdu")

    qs = "&".join([f"{quote(k, safe='')}={quote(v, safe='')}" for k, v in params.items()])
    return RedirectResponse(url=f"/?{qs}", status_code=307)


@app.get("/api/open-rgb-options")
async def open_rgb_options(include_availability: bool = Query(False)):
    if include_availability:
        loop = asyncio.get_running_loop()
        executor = getattr(app.state, "thread_executor", None)
        sets = await loop.run_in_executor(
            executor,
            _open_rgb_available_examples,
            True,
        )
    else:
        sets = _open_rgb_available_examples(include_availability=False)
    return {
        "sets": sets,
        "hst_filters": RGB_OPEN_HST_FILTERS,
        "jwst_filters": RGB_OPEN_JWST_FILTERS,
    }


@app.get("/api/galaxy-filters")
async def galaxy_filters(filepath: str = Query(..., description="Currently open FITS path")):
    """Other filters of the same galaxy, ordered short wavelength to long."""
    loop = asyncio.get_running_loop()
    executor = getattr(app.state, "thread_executor", None)
    return await loop.run_in_executor(executor, _galaxy_filter_siblings, filepath)


@app.get("/api/ned-overview")
async def ned_overview(name: str = Query(..., description="NED object name, for example NGC 4254")):
    """One-row NED overview for the galaxy named on the filter rail."""
    target = " ".join(str(name or "").split())
    if not target:
        raise HTTPException(status_code=400, detail="Missing galaxy name")
    url = "https://ned.ipac.caltech.edu/NED::API/OverviewOfObject?TARGET=" + quote(target)

    def fetch() -> bytes:
        response = requests.get(
            url,
            headers={"User-Agent": "Neloura", "Accept": "application/xml, text/xml"},
            timeout=30,
            allow_redirects=True,
        )
        response.raise_for_status()
        return response.content

    loop = asyncio.get_running_loop()
    executor = getattr(app.state, "thread_executor", None)
    try:
        content = await loop.run_in_executor(executor, fetch)
    except Exception as exc:
        logger.warning("NED overview failed for %s: %s", target, exc)
        raise HTTPException(status_code=502, detail="NED could not be reached") from exc
    return Response(content=content, media_type="application/xml")


_GENERIC_OBJECT_NAMES = {
    "sci", "err", "con", "wht", "var", "primary", "image", "maps",
    "unknown", "field", "sky", "ext", "data", "flux", "none", "null",
    "na", "n/a", "mosaic", "cutout", "preview", "hdul", "extension",
}


def _fits_file_for_header(filepath: str) -> Path:
    if ".." in str(filepath or ""):
        raise HTTPException(status_code=400, detail="Invalid file path.")
    full_path = Path(filepath)
    if not full_path.exists() and not str(filepath).startswith(FILES_DIRECTORY):
        full_path = Path(FILES_DIRECTORY) / filepath
    if not full_path.exists():
        raise HTTPException(status_code=404, detail="FITS file not found")
    return full_path


def _object_card(header) -> str:
    try:
        text = str(header.get("OBJECT") or "").strip()
    except Exception:
        return ""
    if not text or text.lower() in _GENERIC_OBJECT_NAMES:
        return ""
    return text


def _celestial_position(header):
    ctype1 = str(header.get("CTYPE1") or "").upper()
    ctype2 = str(header.get("CTYPE2") or "").upper()
    if "RA" not in ctype1 or "DEC" not in ctype2:
        return None
    try:
        ra = float(header.get("CRVAL1"))
        dec = float(header.get("CRVAL2"))
    except (TypeError, ValueError):
        return None
    if ra != ra or dec != dec:
        return None
    return ra, dec


def _galaxy_token_from_object(text: str) -> str | None:
    token = _galaxy_token_from_text(text)
    if token:
        return token
    match = re.search(r"messier\s*0*(\d{1,3})", str(text or "").lower())
    if match:
        return f"m{int(match.group(1))}"
    return None


def _header_name_and_position(path: Path, hdu_index: int):
    object_name = ""
    position = None
    with fits.open(path, memmap=True, lazy_load_hdus=True, do_not_scale_image_data=True) as hdul:
        order = []
        for index in (hdu_index, 0):
            if 0 <= index < len(hdul) and index not in order:
                order.append(index)
        for index in range(len(hdul)):
            if index not in order:
                order.append(index)
            if len(order) >= 12:
                break
        for index in order:
            header = hdul[index].header
            if not object_name:
                object_name = _object_card(header)
            if position is None:
                position = _celestial_position(header)
            if object_name and position is not None:
                break
    return object_name, position


def _votable_rows(xml_bytes: bytes) -> list[dict]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []
    for element in root.iter():
        if element.tag.split("}")[-1] != "PARAM":
            continue
        if element.attrib.get("name") == "QUERY_STATUS" and str(element.attrib.get("value") or "").upper() == "ERROR":
            return []
    rows = []
    for table in root.iter():
        if table.tag.split("}")[-1] != "TABLE":
            continue
        fields = [field.attrib.get("name") or "" for field in table.iter() if field.tag.split("}")[-1] == "FIELD"]
        for tr in table.iter():
            if tr.tag.split("}")[-1] != "TR":
                continue
            cells = [(td.text or "").strip() for td in list(tr) if td.tag.split("}")[-1] == "TD"]
            if fields and len(cells) >= len(fields):
                rows.append({name: cells[index] for index, name in enumerate(fields) if name})
        if rows:
            break
    return rows


def _ned_fetch_bytes(url: str) -> bytes:
    response = requests.get(
        url,
        headers={"User-Agent": "Neloura", "Accept": "application/xml, text/xml"},
        timeout=30,
        allow_redirects=True,
    )
    response.raise_for_status()
    return response.content


def _galaxy_from_ned_object(object_name: str) -> str:
    target = " ".join(str(object_name or "").split())
    if len(target) < 3:
        return ""
    xml = _ned_fetch_bytes("https://ned.ipac.caltech.edu/NED::API/OverviewOfObject?TARGET=" + quote(target))
    rows = _votable_rows(xml)
    if not rows:
        return ""
    row = rows[0]
    kind = str(row.get("Physical Type") or "").upper()
    cross = str(row.get("Cross-identifications") or "")
    asked = _galaxy_token_from_object(target)
    if asked and (kind.startswith("G") or any(_galaxy_token_from_object(part) == asked for part in cross.split(";"))):
        return asked
    for part in cross.split(";"):
        token = _galaxy_token_from_object(part)
        if token:
            return token
    return ""


def _galaxy_from_ned_position(ra: float, dec: float) -> str:
    url = (
        "https://ned.ipac.caltech.edu/NED::API/ConeSearchByPosition"
        f"?LON={ra}d&LAT={dec}&CSYS=Equatorial&EQUINOX=J2000.0&RADIUS=1&MAXREC=15"
    )
    rows = _votable_rows(_ned_fetch_bytes(url))
    galaxies = []
    for row in rows:
        name = str(row.get("Object Name") or "")
        kind = str(row.get("Phys Type") or row.get("Physical Type") or "").upper()
        token = _galaxy_token_from_object(name)
        if not token and not kind.startswith("G"):
            continue
        if not token:
            continue
        try:
            separation = float(row.get("Separation") or "")
        except ValueError:
            continue
        galaxies.append((separation, token))
    if not galaxies:
        return ""
    galaxies.sort(key=lambda item: item[0])
    nearest, token = galaxies[0]
    if nearest > 1:
        return ""
    if len(galaxies) > 1 and galaxies[1][0] < nearest * 2 and nearest > 0.05:
        return ""
    return token


def _ned_identify_file(filepath: str, hdu_index: int) -> str:
    path = _fits_file_for_header(filepath)
    object_name, position = _header_name_and_position(path, int(hdu_index))
    if object_name:
        try:
            galaxy = _galaxy_from_ned_object(object_name)
        except Exception as exc:
            logger.warning("NED object lookup failed for %s: %s", object_name, exc)
            galaxy = ""
        if galaxy:
            return galaxy
    if position is None:
        return ""
    try:
        return _galaxy_from_ned_position(position[0], position[1])
    except Exception as exc:
        logger.warning("NED position lookup failed: %s", exc)
        return ""


@app.get("/api/ned-identify")
async def ned_identify(
    filepath: str = Query(..., description="Open FITS path whose header names no galaxy"),
    hdu: int = Query(0, description="HDU to read first"),
):
    """Resolve a galaxy from the FITS header through NED. Empty when none is clear."""
    loop = asyncio.get_running_loop()
    executor = getattr(app.state, "thread_executor", None)
    try:
        galaxy = await loop.run_in_executor(executor, _ned_identify_file, filepath, int(hdu))
    except Exception as exc:
        logger.warning("NED identify failed for %s: %s", filepath, exc)
        galaxy = ""
    return {"galaxy": galaxy or ""}


@app.get("/open-rgb")
@app.get("/open-rgb/")
@app.get("/open-rgb/{spec:path}")
async def open_rgb_viewer(
    request: Request,
    spec: str = "",
    galaxy: str | None = Query(default=None),
    filters: str | None = Query(default=None),
):
    """
    Pretty route for opening an RGB composite by galaxy and filter names.

    Examples:
      /open-rgb/ngc0628-f336w-f555w-f814w-f770w-f1130w
      /open-rgb/HST-RGB-ngc0628-f336w-f555w-f814w
      /open-rgb/?galaxy=ngc0628&filters=f336w-f555w-f814w
    """
    parsed_galaxy, parsed_filters = _parse_open_rgb_spec(spec, galaxy, filters)
    if not parsed_galaxy or not parsed_filters:
        return JSONResponse(content={
            "usage": "/open-rgb/{galaxy}-{filter1}-{filter2}-...",
            "example": "/open-rgb/ngc0628-f336w-f555w-f814w-f770w-f1130w",
            "hst_filters": RGB_OPEN_HST_FILTERS,
            "jwst_filters": RGB_OPEN_JWST_FILTERS,
        })
    if len(parsed_filters) > 5:
        raise HTTPException(status_code=400, detail="open-rgb supports up to 5 filters")

    invalid = [f for f in parsed_filters if f not in RGB_OPEN_FILTERS and f != "F435W"]
    if invalid:
        raise HTTPException(
            status_code=400,
            detail={
                "error": f"Unsupported RGB filter(s): {', '.join(invalid)}",
                "hst_filters": RGB_OPEN_HST_FILTERS,
                "jwst_filters": RGB_OPEN_JWST_FILTERS,
            },
        )

    loop = asyncio.get_running_loop()
    executor = getattr(app.state, "thread_executor", None)
    channel_files, missing = await loop.run_in_executor(
        executor,
        _open_rgb_resolve_channel_files,
        parsed_galaxy,
        parsed_filters,
    )

    if missing:
        raise HTTPException(
            status_code=404,
            detail={
                "error": f"No FITS file found for {parsed_galaxy}: {', '.join(missing)}",
                "galaxy": parsed_galaxy,
                "missing_filters": missing,
                "hst_filters": RGB_OPEN_HST_FILTERS,
                "jwst_filters": RGB_OPEN_JWST_FILTERS,
            },
        )

    params: dict[str, str] = {}
    try:
        for k, v in request.query_params.multi_items():
            if not k or k in {"galaxy", "filters", "rgb_galaxy", "rgb_filters", "rgb_files", "rgb_title"}:
                continue
            params[str(k)] = str(v)
    except Exception:
        params = {}

    params["rgb_galaxy"] = parsed_galaxy
    params["rgb_filters"] = "-".join(parsed_filters)
    params["rgb_title"] = _open_rgb_title(parsed_galaxy, parsed_filters)
    params["rgb_files"] = json.dumps(channel_files, separators=(",", ":"))
    qs = "&".join([f"{quote(k, safe='')}={quote(v, safe='')}" for k, v in params.items()])
    return RedirectResponse(url=f"/?{qs}", status_code=307)

@app.get("/search")
@app.get("/open-files-search")  # backward-compatible alias
async def open_files_search(
    request: Request,
    q: str = Query("", description="Text to fill into the in-app file browser search box"),
):
    """
    Open Neloura and pre-fill the file browser search input (#files-search-input).

    Example:
      /search?q=ngc0628

    Redirects to:
      /?files_search=<q>
    """
    return _redirect_to_files_search(request, q)


@app.get("/search/{q:path}")
async def open_files_search_path(request: Request, q: str):
    """
    Path-parameter variant of /search:

      /search/ngc0628

    Redirects to:
      /?files_search=ngc0628
    """
    return _redirect_to_files_search(request, q)


def _redirect_to_files_search(request: Request, q: str):
    params: dict[str, str] = {}
    try:
        for k, v in request.query_params.multi_items():
            if not k:
                continue
            if k in ("files_search", "q"):
                continue
            params[str(k)] = str(v)
    except Exception:
        params = {}

    params["files_search"] = str(q or "")
    qs = "&".join([f"{quote(k, safe='')}={quote(v, safe='')}" for k, v in params.items()])
    return RedirectResponse(url=f"/?{qs}", status_code=307)

@app.get("/")
async def home():
    # Prevent browsers/proxies from caching HTML; the HTML controls JS/CSS cache-busting via ?v=...
    # If index.html is cached, clients may keep running old JS even after deploys.
    return FileResponse(
        f"{STATIC_DIRECTORY}/index.html",
        media_type="text/html",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )

@app.get("/favicon.ico")
async def favicon():
    # Serve existing favicon path; fall back to png if .ico missing
    try:
        return FileResponse(f"{STATIC_DIRECTORY}/logo/favicon.ico")
    except Exception:
        return FileResponse(f"{STATIC_DIRECTORY}/logo/favicon-32x32.png")

@app.get("/list-catalogs/")
async def list_catalogs():
    """List available catalog files."""
    try:
        catalogs = []
        seen = set()
        roots = [
            Path(CATALOGS_DIRECTORY),
            Path(UPLOADS_DIRECTORY),
        ]
        for root in roots:
            if not root.exists() or not root.is_dir():
                continue
            for pattern in ("*.fits", "*.fit", "*.fts", "*.csv", "*.ecsv", "*.tsv", "*.txt"):
                for file_path in root.glob(pattern):
                    if not file_path.is_file():
                        continue
                    if root == Path(UPLOADS_DIRECTORY):
                        rel_path = f"{UPLOADS_DIRECTORY}/{file_path.name}"
                    elif root == Path(CATALOGS_DIRECTORY):
                        rel_path = f"{CATALOGS_DIRECTORY}/{file_path.name}"
                    else:
                        try:
                            rel_path = file_path.relative_to(Path.cwd()).as_posix()
                        except Exception:
                            rel_path = str(file_path).replace("\\", "/")
                    key = rel_path.lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    catalogs.append({
                        "name": file_path.name,
                        "path": rel_path,
                        "size": file_path.stat().st_size,
                        "modified": file_path.stat().st_mtime
                    })
        catalogs.sort(key=lambda item: item["name"].lower())
        
        return JSONResponse(content={"catalogs": catalogs})
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to list catalogs: {str(e)}"}
        )


class SegmentOpenRequest(BaseModel):
    segment_name: str
    color_map: Optional[str] = None
    force_reproject: Optional[bool] = False


@app.get("/segments/list/")
async def list_segments():
    """List available segmentation FITS overlays under files/segments."""
    try:
        segments = []
        seen = set()
        if SEGMENTS_DIRECTORY.exists():
            for pattern in ("*.fits", "*.fit"):
                for file_path in SEGMENTS_DIRECTORY.rglob(pattern):
                    if not file_path.is_file():
                        continue
                    rel = file_path.relative_to(SEGMENTS_DIRECTORY)
                    key = str(rel).replace("\\", "/")
                    if key in seen:
                        continue
                    seen.add(key)
                    stat = file_path.stat()
                    segments.append({
                        "name": key,
                        "size": stat.st_size,
                        "modified": stat.st_mtime
                    })
        segments.sort(key=lambda entry: entry["name"].lower())
        return JSONResponse(content={"segments": segments})
    except Exception as exc:
        logger.error("Failed to list segments: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to list segments: {exc}"}
        )


@app.post("/segments/open/")
async def open_segment_overlay(request: Request, payload: SegmentOpenRequest):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data
    segment_path = _resolve_segment_path(payload.segment_name)
    base_header, base_shape, base_file_id, _ = _get_base_header_and_shape(session_data)
    segment_id, generator = await _get_or_create_segment_generator(
        session_data,
        payload.segment_name,
        segment_path,
        payload.color_map,
        base_file_id=base_file_id
    )
    segment_shape = (int(generator.height), int(generator.width))
    needs_reprojection = False
    repro_reasons = []
    alignment_summary = None
    if base_header is not None and base_shape is not None:
        needs_reprojection, repro_reasons, alignment_summary = _compare_segment_alignment(
            base_header,
            base_shape,
            generator.header,
            segment_shape
        )
    elif payload.force_reproject:
        raise HTTPException(status_code=400, detail="Cannot reproject segment: base FITS header unavailable.")

    reprojected = False
    if needs_reprojection and payload.force_reproject:
        if base_header is None or base_shape is None:
            raise HTTPException(status_code=400, detail="Cannot reproject segment: base FITS header unavailable.")
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(
                app.state.thread_executor,
                functools.partial(_reproject_segment_to_base, generator, base_header, base_shape)
            )
            segment_shape = (int(generator.height), int(generator.width))
            reprojected = True
            needs_reprojection = False
        except Exception as exc:
            logger.error("Failed to reproject segment %s: %s", payload.segment_name, exc)
            raise HTTPException(status_code=500, detail=f"Reprojection failed: {exc}")

    if needs_reprojection and not payload.force_reproject:
        return {
            "segment_id": segment_id,
            "segment_name": payload.segment_name,
            "needs_reprojection": True,
            "reprojection_reasons": repro_reasons,
            "reprojection_summary": alignment_summary
        }

    info = generator.get_tile_info()
    info.update({
        "segment_id": segment_id,
        "segment_name": payload.segment_name,
        "needs_reprojection": False,
        "reprojected": reprojected,
        "palettePreview": generator.get_palette_preview(),
        "reprojection_reasons": repro_reasons or []
    })
    if alignment_summary:
        summary_copy = dict(alignment_summary)
        if reprojected:
            summary_copy["reprojected"] = True
        info["reprojection_summary"] = summary_copy
    return info


@app.get("/segments-tile/{segment_id}/{level}/{x}/{y}")
async def get_segment_tile(request: Request, segment_id: str, level: int, x: int, y: int):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data
    generator, _ = _get_segment_generator_by_id(session_data, segment_id)
    if generator is None:
        raise HTTPException(status_code=404, detail="Segment overlay not initialized")
    loop = asyncio.get_running_loop()
    tile_bytes = await loop.run_in_executor(
        app.state.thread_executor,
        functools.partial(generator.get_tile, level, x, y)
    )
    if not tile_bytes:
        raise HTTPException(status_code=404, detail="Tile unavailable")
    headers = {
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache",
    }
    return Response(content=tile_bytes, media_type="image/png", headers=headers)


@app.get("/probe-segment-pixel/")
async def probe_segment_pixel(
    request: Request,
    segment_id: str = Query(...),
    x: int = Query(...),
    y: int = Query(...),
    origin: str = Query("bottom"),
):
    """
    Probe a single pixel from the currently-loaded segment overlay (integer label map).

    - Uses the in-session SegmentTileGenerator (already memmapped/loaded/flipped as needed)
    - No caching
    - Coordinates are in the same convention used by the UI readout:
      x is 0..width-1, y is 0..height-1 with origin="bottom" meaning y=0 at bottom.
    """
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    generator, _ = _get_segment_generator_by_id(session_data, segment_id)
    if generator is None:
        raise HTTPException(status_code=404, detail="Segment overlay not initialized")

    try:
        generator._ensure_image_data_loaded()
        width = int(getattr(generator, "width", 0) or 0)
        height = int(getattr(generator, "height", 0) or 0)
        if width <= 0 or height <= 0:
            raise HTTPException(status_code=400, detail="Segment overlay has invalid dimensions")

        x_idx = int(x)
        y_in = int(y)
        # Convert UI "bottom" origin into array "top" origin (OpenSeadragon / numpy indexing)
        y_idx = int(height - 1 - y_in) if origin.lower().startswith("bottom") else int(y_in)

        if not (0 <= x_idx < width and 0 <= y_idx < height):
            return JSONResponse(
                content={"value": None, "x": x_idx, "y": y_idx, "origin": origin, "segment_id": segment_id, "detail": "Out of bounds"},
                status_code=200,
            )

        data = getattr(generator, "image_data", None)
        if data is None:
            raise HTTPException(status_code=500, detail="Segment data not available")

        try:
            label = int(data[y_idx, x_idx])
        except Exception:
            label = None

        return JSONResponse(content={"value": label, "x": x_idx, "y": y_idx, "origin": origin, "segment_id": segment_id}, status_code=200)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"probe-segment-pixel failed: {e}")

@app.post("/ast-plot/")
async def ast_plot(request: AstPlotRequest):
    try:
        base_dir = Path(".").resolve()

        # Resolve possible relative paths against CATALOGS_DIRECTORY or project root
        def resolve_path(p: str) -> str:
            for candidate in [base_dir / CATALOGS_DIRECTORY / p, base_dir / p]:
                if Path(candidate).exists():
                    return str(candidate)
            return str(p)

        request.fakeCatalogFile = resolve_path(request.fakeCatalogFile)
        request.detectedCatalogFile = resolve_path(request.detectedCatalogFile)

        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, compute_ast_plot, request)
        return JSONResponse(content=result)
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
@app.post("/ast-inject/")
async def ast_inject(request: AstInjectRequest):
    try:
        # Resolve file paths before passing to the executor
        base_dir = Path(".").resolve()
        
        fits_file_path = None
        possible_fits_paths = [base_dir / FILES_DIRECTORY / request.fitsFile, base_dir / request.fitsFile]
        for path in possible_fits_paths:
            if path.exists():
                fits_file_path = str(path)
                break
        
        psf_file_path = None
        tried_psf_paths = []
        if request.psfFile:
            # Try as provided, and under PSF_DIRECTORY (also try basename)
            from pathlib import PurePath as _PurePath
            _psf_name = str(_PurePath(request.psfFile).name)
            possible_psf_paths = [
                base_dir / PSF_DIRECTORY / request.psfFile,
                base_dir / request.psfFile,
                base_dir / PSF_DIRECTORY / _psf_name,
                base_dir / _psf_name,
            ]
            for path in possible_psf_paths:
                tried_psf_paths.append(str(path))
                if path.exists():
                    psf_file_path = str(path)
                    break
        else:
            tried_psf_paths.append("<missing psfFile in request>")

        catalog_file_path = None
        if request.useSeparation and request.catalogFile:
            possible_catalog_paths = [base_dir / CATALOGS_DIRECTORY / request.catalogFile, base_dir / request.catalogFile]
            for path in possible_catalog_paths:
                if path.exists():
                    catalog_file_path = str(path)
                    break

        # Validate required inputs before dispatching heavy work
        if not fits_file_path:
            raise HTTPException(status_code=404, detail=f"FITS file not found. Provided: {request.fitsFile}")
        if not psf_file_path:
            raise HTTPException(status_code=404, detail=f"PSF file not found. Provided: {request.psfFile}; tried: {tried_psf_paths}")

        # Update the request object with the full paths
        request.fitsFile = fits_file_path
        request.psfFile = psf_file_path
        request.catalogFile = catalog_file_path

        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, inject_sources, request)
        return JSONResponse(content=result)
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
def _pixel_scale_path_allowed(candidate: Path, roots: list[Path]) -> bool:
    """Allow a file whose path is under files/, kernels/, or psf/.

    Symlinks are kept. The file browser stores paths like
    PHANGS-JWST/image.fits under files/, and that folder is often a symlink
    to a data disk. Resolving it first makes the real path look forbidden.
    """
    try:
        logical = candidate.absolute()
    except Exception:
        logical = candidate
    try:
        resolved = candidate.resolve()
    except Exception:
        resolved = logical
    for root in roots:
        try:
            root_abs = root.absolute()
        except Exception:
            root_abs = root
        try:
            root_resolved = root.resolve()
        except Exception:
            root_resolved = root_abs
        for path in (logical, resolved):
            for base in (root_abs, root_resolved):
                try:
                    if path.is_relative_to(base):
                        return True
                except Exception:
                    continue
    logical_text = str(logical).replace("\\", "/")
    resolved_text = str(resolved).replace("\\", "/")
    return (
        logical_text.startswith("/content/drive/")
        or resolved_text.startswith("/content/drive/")
        or logical_text.startswith("content/drive/")
    )


@app.get("/get-pixel-scale/{filepath:path}")
async def get_pixel_scale(filepath: str):
    """
    Calculates the pixel scale of a FITS file in arcseconds per pixel.
    """
    raw = str(filepath or "").replace("\\", "/").strip()
    if not raw or "\x00" in raw or any(part == ".." for part in raw.split("/")):
        raise HTTPException(status_code=400, detail="Invalid file path.")

    roots = [
        Path(FILES_DIRECTORY),
        Path(KERNELS_DIRECTORY),
        Path(PSF_DIRECTORY),
    ]
    # Browser paths are relative to files/. Check those roots before a bare
    # project-relative path so a same-named folder outside files/ cannot win.
    candidates = [root / raw.lstrip("/") for root in roots]
    candidates.append(Path(raw))

    full_path = None
    saw_existing_outside = False
    for candidate in candidates:
        try:
            exists = candidate.exists()
        except OSError:
            continue
        if not exists:
            continue
        if _pixel_scale_path_allowed(candidate, roots):
            full_path = candidate
            break
        saw_existing_outside = True

    if full_path is None:
        if saw_existing_outside:
            raise HTTPException(status_code=403, detail="Access to this file path is forbidden.")
        raise HTTPException(status_code=404, detail=f"File not found: {filepath}")

    try:
        with fits.open(full_path) as hdul:
            # Find the first HDU with a valid WCS
            header, wcs = None, None
            # Find the first HDU with a valid header and data.
            for hdu in hdul:
                if hdu.header and hdu.data is not None and hdu.data.ndim >= 2:
                    header = hdu.header
                    try:
                        wcs = WCSpy(header)
                    except Exception:
                        wcs = None
                    # Stop at the first valid HDU
                    break
            
            if header is None:
                raise HTTPException(status_code=400, detail="No valid image HDU found in FITS file.")

        pixel_scale = get_pixel_scale_from_header(header, wcs)
        return {"filepath": filepath, "pixel_scale_arcsec": pixel_scale}

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"An error occurred: {str(e)}")
@app.get("/load-catalog/{catalog_name:path}")
async def load_catalog_endpoint(request: Request, catalog_name: str):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    try:
        # Debug incoming query/headers for overrides visibility
        try:
            print(f"[load_catalog] URL: {str(request.url)}")
            print(f"[load_catalog] Query params: {dict(request.query_params)}")
            try:
                hdr = request.headers
                print(f"[load_catalog] Header overrides: X-RA-Col={hdr.get('x-ra-col')} X-DEC-Col={hdr.get('x-dec-col')} X-Size-Col={hdr.get('x-size-col')}")
                hk = list(hdr.keys())
                print(f"[load_catalog] Header keys: {hk[:15]}{' ...' if len(hk)>15 else ''}")
            except Exception:
                pass
            try:
                raw_headers = request.scope.get('headers') or []
                sample = [(k.decode('latin1'), v.decode('latin1')) for k, v in raw_headers[:10]]
                print(f"[load_catalog] Raw headers sample: {sample}")
            except Exception:
                pass
        except Exception:
            pass

        # Resolve catalog path (support files/uploads/... and absolute)
        base_dir = Path('.') .resolve()
        p: Optional[Path] = None
        if Path(catalog_name).is_absolute():
            p = Path(catalog_name)
        else:
            for candidate in [
                base_dir / catalog_name,
                base_dir / UPLOADS_DIRECTORY / catalog_name,
                base_dir / FILES_DIRECTORY / catalog_name,
                base_dir / CATALOGS_DIRECTORY / catalog_name,
            ]:
                try:
                    if candidate.is_file():
                        p = candidate; break
                except Exception:
                    continue
        if p is None or not p.is_file():
            return JSONResponse(status_code=404, content={"error": f"Catalog file not found: {catalog_name}"})
        catalog_path = str(p)

        # Remove global clear; keep per-session state only
        # session_data["loaded_catalogs"] = {}  # Optional: per-session catalog cache map

        try:
            # Ensure RA/DEC overrides are present. If missing, derive from table columns.
            qp = dict(getattr(request, 'query_params', {}) or {})
            ra_q = qp.get('ra_col')
            dec_q = qp.get('dec_col')
            size_q = qp.get('size_col') or qp.get('resolution_col')
            if not ra_q or not dec_q:
                try:
                    # Use the resolved catalog path (may live under files/uploads/).
                    tbl = get_astropy_table_from_catalog(catalog_path, Path(CATALOGS_DIRECTORY))
                    if tbl is not None:
                        ra_guess, dec_guess = detect_coordinate_columns(tbl.colnames)
                        if ra_guess and dec_guess:
                            print(f"[load_catalog] Derived overrides: ra_col={ra_guess} dec_col={dec_guess} (no client overrides)")
                            # Build a lightweight request-like wrapper carrying overrides
                            class _ReqShim:
                                def __init__(self, base_req, ra, dec, size):
                                    self.state = getattr(base_req, 'state', None)
                                    self._qp = { 'ra_col': ra, 'dec_col': dec }
                                    if size:
                                        self._qp['size_col'] = size
                                    self.query_params = self._qp
                                    # Merge headers with X-RA/DEC for robustness
                                    base_headers = {}
                                    try:
                                        base_headers = dict(getattr(base_req, 'headers', {}) or {})
                                    except Exception:
                                        base_headers = {}
                                    base_headers = {k.lower(): v for k, v in base_headers.items()}
                                    base_headers['x-ra-col'] = ra
                                    base_headers['x-dec-col'] = dec
                                    if size:
                                        base_headers['x-size-col'] = size
                                    self.headers = base_headers
                                    # ASGI scope headers (bytes)
                                    try:
                                        scope_headers = list(getattr(base_req, 'scope', {}).get('headers') or [])
                                    except Exception:
                                        scope_headers = []
                                    scope_headers.extend([
                                        (b'x-ra-col', str(ra).encode('latin1')),
                                        (b'x-dec-col', str(dec).encode('latin1'))
                                    ])
                                    if size:
                                        scope_headers.append((b'x-size-col', str(size).encode('latin1')))
                                    self.scope = { 'headers': scope_headers }
                            request = _ReqShim(request, ra_guess, dec_guess, size_q)
                except Exception:
                    pass

            # Pass (possibly wrapped) request so load_catalog_data can use session-scoped state and overrides
            loop = asyncio.get_running_loop()
            catalog_data = await loop.run_in_executor(
                None,
                lambda: load_catalog_data(catalog_path, request)
            )
            if not catalog_data:
                return JSONResponse(status_code=500, content={"error": "Failed to load catalog data"})
        except Exception as e:
            return JSONResponse(status_code=500, content={"error": f"Failed to load catalog data: {str(e)}"})

        # Optionally pre-load table to compute boolean columns (keep global mapping cache read-only or per-session)
        try:
            with fits.open(catalog_path) as hdul:
                table_hdu = None
                for i, hdu in enumerate(hdul):
                    if isinstance(hdu, (fits.BinTableHDU, fits.TableHDU)):
                        table_hdu = hdu
                        break

                boolean_columns = []
                if table_hdu is not None:
                    table = Table(table_hdu.data)
                    if len(table) > 0:
                        for col_name in table.colnames:
                            try:
                                val = table[col_name][0]
                                if isinstance(val, (bool, np.bool_)) or (isinstance(val, (str, np.str_)) and val.lower() in ('true', 'false')) or (isinstance(val, (int, np.integer)) and val in (0, 1)):
                                    boolean_columns.append(col_name)
                            except Exception:
                                continue

                    # If needed, attach boolean column hints to each object in catalog_data here (left as-is)

        except Exception:
            pass

        return JSONResponse(content=catalog_data)
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Failed to load catalog: {str(e)}"})


def _sanitize_json_value(value):
    """
    Plotter-safe JSON sanitization:
    - Converts numpy scalars to Python scalars
    - Converts NaN/Inf floats to None (Starlette JSONResponse uses allow_nan=False)
    - Recurses through dict/list/tuple
    """
    try:
        # numpy scalar -> python scalar
        if isinstance(value, np.generic):
            value = value.item()
    except Exception:
        pass

    # floats: replace NaN/Inf with None
    try:
        if isinstance(value, float):
            if not np.isfinite(value):
                return None
            return value
    except Exception:
        pass

    # basic types
    if value is None or isinstance(value, (str, int, bool)):
        return value

    # bytes
    if isinstance(value, (bytes, bytearray)):
        try:
            return value.decode("utf-8", errors="ignore")
        except Exception:
            return None

    # Path-like
    try:
        if isinstance(value, Path):
            return str(value)
    except Exception:
        pass

    # numpy arrays / array-likes
    try:
        if isinstance(value, np.ndarray):
            return [_sanitize_json_value(v) for v in value.tolist()]
    except Exception:
        pass

    # mappings
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            try:
                kk = str(k)
            except Exception:
                kk = "key"
            out[kk] = _sanitize_json_value(v)
        return out

    # iterables
    if isinstance(value, (list, tuple, set)):
        return [_sanitize_json_value(v) for v in value]

    # fallback: try string
    try:
        return str(value)
    except Exception:
        return None


@app.get("/plotter/load-catalog/{catalog_name:path}")
async def plotter_load_catalog_endpoint(request: Request, catalog_name: str):
    """
    Plotter-only wrapper around load_catalog_data that guarantees JSON-safe output.
    This avoids breaking other flows that depend on the existing /load-catalog endpoint.
    """
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")

    try:
        base_dir = Path('.').resolve()
        p: Optional[Path] = None
        if Path(catalog_name).is_absolute():
            p = Path(catalog_name)
        else:
            for candidate in [
                base_dir / catalog_name,
                base_dir / UPLOADS_DIRECTORY / catalog_name,
                base_dir / FILES_DIRECTORY / catalog_name,
                base_dir / CATALOGS_DIRECTORY / catalog_name,
            ]:
                try:
                    if candidate.is_file():
                        p = candidate
                        break
                except Exception:
                    continue
        if p is None or not p.is_file():
            return JSONResponse(status_code=404, content={"error": f"Catalog file not found: {catalog_name}"})

        loop = asyncio.get_running_loop()
        raw = await loop.run_in_executor(None, lambda: load_catalog_data(str(p), request))
        if not raw:
            return JSONResponse(status_code=500, content={"error": "Failed to load catalog data"})

        safe = _sanitize_json_value(raw)
        return JSONResponse(content=safe)
    except HTTPException:
        raise
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Failed to load catalog (plotter): {str(e)}"})

@app.post("/upload-catalog/")
async def upload_catalog(file: UploadFile = File(...)):
    """Uploads a FITS catalog file, adding a timestamp to avoid overwrites."""
    try:
        # Save into files/uploads (not catalogs/)
        uploads_dir = Path(UPLOADS_DIRECTORY)
        uploads_dir.mkdir(parents=True, exist_ok=True)

        # Generate a unique filename with a timestamp
        original_stem = Path(file.filename).stem
        original_suffix = Path(file.filename).suffix or ".fits"
        # Ensure uploaded catalogs are clearly prefixed, keep original name
        prefixed_stem = original_stem if original_stem.lower().startswith("upload_") else f"upload_{original_stem}"
        unique_filename = f"{prefixed_stem}{original_suffix}"
        # If a file with the same name exists, append an incrementing suffix to avoid overwrite
        counter = 1
        while (uploads_dir / unique_filename).exists():
            unique_filename = f"{prefixed_stem}_{counter}{original_suffix}"
            counter += 1
        upload_path = uploads_dir / unique_filename

        # Basic check to prevent excessively large uploads (optional)
        # max_size = 500 * 1024 * 1024 # 500 MB limit
        # if file.size > max_size:
        #     raise HTTPException(status_code=413, detail=f"File size exceeds limit ({max_size // 1024 // 1024} MB)")

        print(f"Attempting to save uploaded catalog as: {upload_path}")

        # Save the uploaded file
        with open(upload_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        
        print(f"Successfully saved catalog: {upload_path}")
        
        # Optional: Clear cache if necessary
        # catalog_cache.pop(unique_filename, None) 
        
        # Return path relative to project root for frontend usage
        rel_path = f"{UPLOADS_DIRECTORY}/{unique_filename}"
        return JSONResponse(content={
            "message": "Catalog uploaded successfully",
            "filename": unique_filename,
            "path": rel_path,
            "filepath": rel_path
        })
    
    except HTTPException as http_exc:
         print(f"HTTP Exception during catalog upload: {http_exc.detail}")
         raise http_exc # Re-raise FastAPI specific exceptions

    except Exception as e:
        print(f"Error during catalog upload: {e}")
        # Clean up partially uploaded file if error occurs
        if 'upload_path' in locals() and upload_path.exists():
            try:
                 upload_path.unlink()
                 print(f"Cleaned up partially uploaded file: {upload_path}")
            except Exception as cleanup_err:
                 print(f"Error cleaning up file {upload_path}: {cleanup_err}")
        
        # Determine appropriate status code
        status_code = 500
        error_detail = f"Failed to upload catalog: {str(e)}"
        # Example: Check for specific errors like disk full (requires OS-specific checks or catching specific exceptions)
        # if isinstance(e, OSError) and e.errno == errno.ENOSPC:
        #    status_code = 507 # Insufficient Storage
        #    error_detail = "Insufficient storage space to save catalog."
            
        return JSONResponse(
            status_code=status_code,
            content={"error": error_detail}
        )
    finally:
        if file and hasattr(file, 'file') and not file.file.closed:
             file.file.close()


@app.get("/catalog-columns/")
async def get_catalog_columns(catalog_name: str):
    """Reads a FITS catalog file and returns the column names from the first BinTableHDU."""
    base_dir = Path(".").resolve()
    catalog_path = None
    try:
        name = catalog_name.strip()
        # Absolute path provided
        if Path(name).is_absolute() and Path(name).is_file():
            catalog_path = Path(name)
        else:
            # If caller passed a files/... path, resolve directly
            if name.startswith(f"{FILES_DIRECTORY}/"):
                p = base_dir / name
                if p.is_file():
                    catalog_path = p
            # Try uploads, files, catalogs, and project root in order
            if catalog_path is None:
                for candidate in [
                    base_dir / UPLOADS_DIRECTORY / name,
                    base_dir / FILES_DIRECTORY / name,
                    base_dir / CATALOGS_DIRECTORY / name,
                    base_dir / name,
                ]:
                    try:
                        if candidate.is_file():
                            catalog_path = candidate
                            break
                    except Exception:
                        continue
    except Exception:
        pass
    if catalog_path is None:
        raise HTTPException(status_code=404, detail=f"Catalog file not found: {catalog_name}")

    try:
        with fits.open(catalog_path) as hdul:
            # Find the first binary table HDU
            bintable_hdu = None
            for hdu in hdul:
                if isinstance(hdu, fits.BinTableHDU):
                    bintable_hdu = hdu
                    break
            
            if bintable_hdu is None:
                raise HTTPException(status_code=400, detail=f"No binary table (catalog data) found in FITS file: {catalog_name}")

            # Extract column names
            column_names = bintable_hdu.columns.names
            return JSONResponse(content={"columns": column_names})

    except FileNotFoundError:
         raise HTTPException(status_code=404, detail=f"Catalog file could not be opened (not found): {catalog_name}")
    except HTTPException as e:
        # Re-raise HTTPExceptions from above
        raise e
    except Exception as e:
        # Catch other potential errors (e.g., corrupted FITS file)
        raise HTTPException(status_code=500, detail=f"Error reading catalog columns for {catalog_name}: {str(e)}")


@app.api_route("/catalog-column-values/", methods=["GET", "POST"])
async def catalog_column_values(request: Request):
    """
    Return values for selected columns for specific row indices.

    This is used by the frontend filter UI (boolean + Conditions) when the overlay records
    do not carry all column values (to keep /catalog-binary fast).

    Body JSON:
      {
        "catalog_name": "cata10_v4_final.fits" (or "catalogs/..." or "files/..."),
        "row_indices": [0, 1, 2, ...],
        "columns": ["colA", "colB", ...]
      }
    """
    if request.method == "GET":
        # Friendly response for accidental browser GETs.
        # The frontend should POST JSON; GET is supported only for debugging.
        raise HTTPException(status_code=405, detail="Use POST with JSON body (catalog_name, row_indices, columns)")

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    catalog_name = (payload.get("catalog_name") or "").strip()
    row_indices = payload.get("row_indices") or []
    columns = payload.get("columns") or []

    if not catalog_name:
        raise HTTPException(status_code=400, detail="Missing catalog_name")
    if not isinstance(row_indices, list) or not all(isinstance(i, (int, float)) for i in row_indices):
        raise HTTPException(status_code=400, detail="row_indices must be a list of integers")
    if not isinstance(columns, list) or not all(isinstance(c, str) for c in columns):
        raise HTTPException(status_code=400, detail="columns must be a list of strings")

    # Normalize ints and de-dup (preserve order)
    try:
        row_indices_int = []
        seen = set()
        for x in row_indices:
            i = int(x)
            if i in seen:
                continue
            seen.add(i)
            row_indices_int.append(i)
    except Exception:
        raise HTTPException(status_code=400, detail="row_indices contains non-integer values")

    # No hard limits: client may request any number of rows/columns.
    # (Large requests may be slow and memory-heavy; the frontend can still chunk.)

    # IMPORTANT: catalogs can come from:
    # - `catalogs/`
    # - `files/`
    # - `files/uploads/` (user uploads)
    # This endpoint must resolve uploads the same way as `/catalog-binary` and `/catalog-columns`,
    # otherwise overlay boolean/condition filtering breaks for uploaded catalogs.
    catalogs_dir = Path(CATALOGS_DIRECTORY)
    try:
        base_dir = Path(".").resolve()
        name = str(catalog_name).strip()
        direct = base_dir / name
        in_catalogs = base_dir / CATALOGS_DIRECTORY / name
        in_files = base_dir / FILES_DIRECTORY / name
        in_uploads = base_dir / UPLOADS_DIRECTORY / name
        if direct.is_file():
            catalogs_dir = base_dir
        elif in_catalogs.is_file():
            catalogs_dir = base_dir / CATALOGS_DIRECTORY
        elif in_uploads.is_file():
            catalogs_dir = base_dir / UPLOADS_DIRECTORY
        elif in_files.is_file():
            catalogs_dir = base_dir / FILES_DIRECTORY
    except Exception:
        pass

    try:
        # Reuse existing helper which also resolves `files/...` and absolute paths.
        table = get_astropy_table_from_catalog(catalog_name, catalogs_dir)
        if table is None:
            raise HTTPException(status_code=404, detail=f"Could not load catalog '{catalog_name}'.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to load catalog '{catalog_name}': {e}")

    nrows = len(table)
    valid_indices = [i for i in row_indices_int if 0 <= i < nrows]

    # Only return columns that exist
    # Case-insensitive match (FITS column names are case sensitive but users often type CO vs co)
    lower_map = {str(c).lower(): str(c) for c in table.colnames}
    cols_exist = []
    for c in columns:
        c2 = lower_map.get(str(c).lower())
        if c2 and c2 not in cols_exist:
            cols_exist.append(c2)

    # Convert astropy/numpy/FITS scalar into JSON-safe Python value.
    # NOTE: Do NOT rely on `_to_py` from other codepaths; this endpoint must be self-contained.
    def _to_json_scalar(v):
        try:
            # Masked values (astropy MaskedColumn / numpy.ma)
            try:
                import numpy.ma as ma
                if v is ma.masked:
                    return None
                # Some astropy elements have `.mask` attribute
                if hasattr(v, "mask") and bool(getattr(v, "mask")):
                    return None
            except Exception:
                pass

            # numpy scalar -> python scalar
            try:
                if isinstance(v, np.generic):
                    v = v.item()
            except Exception:
                pass

            # bytes -> str
            if isinstance(v, (bytes, bytearray)):
                try:
                    return v.decode("utf-8", errors="ignore")
                except Exception:
                    return None

            # FITS-style boolean encodings
            if isinstance(v, (str, np.str_)):
                s = str(v).strip()
                if not s:
                    return ""
                u = s.upper()
                if u in ("T", "TRUE", "Y", "YES"):
                    return True
                if u in ("F", "FALSE", "N", "NO"):
                    return False
                return s

            # Keep plain JSON types
            if v is None or isinstance(v, (bool, int)):
                return v

            # floats: sanitize NaN/Inf
            if isinstance(v, float):
                return None if (np.isnan(v) or np.isinf(v)) else v

            # numpy integers/floats
            if isinstance(v, (np.integer,)):
                return int(v)
            if isinstance(v, (np.floating,)):
                vf = float(v)
                return None if (np.isnan(vf) or np.isinf(vf)) else vf

            # Fallback: try existing sanitizer (handles dict/list/ndarray)
            return _sanitize_json_value(v)
        except Exception:
            return None

    # Build response as per-column arrays aligned with `valid_indices`
    values = {}
    for col in cols_exist:
        out = []
        try:
            coldata = table[col]
            for i in valid_indices:
                try:
                    v = _to_json_scalar(coldata[i])
                    out.append(v)
                except Exception:
                    out.append(None)
        except Exception:
            out = [None for _ in valid_indices]
        values[col] = out

    return JSONResponse(content={
        "catalog_name": catalog_name,
        "row_indices": valid_indices,
        "columns": cols_exist,
        "values": values
    })

# NEW ENDPOINT: Save Catalog Column Mapping
@app.post("/save-catalog-mapping/")
async def save_catalog_mapping(request: Request):
    """Saves the user-defined mapping between standard fields (RA, Dec, etc.) and catalog columns."""
    try:
        mapping_data = await request.json()
        catalog_name = mapping_data.get('catalog_name')
        ra_col = mapping_data.get('ra_col')
        dec_col = mapping_data.get('dec_col')
        # Optional: Get other mapped columns like resolution/size if needed
        resolution_col = mapping_data.get('resolution_col') 

        if not catalog_name or not ra_col or not dec_col:
            raise HTTPException(status_code=400, detail="Missing required mapping fields: catalog_name, ra_col, dec_col")

        # Store the mapping
        catalog_column_mappings[catalog_name] = {
            "ra_col": ra_col,
            "dec_col": dec_col
        }
        if resolution_col:
            catalog_column_mappings[catalog_name]["resolution_col"] = resolution_col
        
        # Persist the mappings
        save_mappings()
        print(f"Saved mapping for {catalog_name}: {catalog_column_mappings[catalog_name]}")
        
        return JSONResponse(content={"message": "Catalog mapping saved successfully"})

    except HTTPException as http_exc:
        raise http_exc # Re-raise FastAPI specific exceptions
    except Exception as e:
        print(f"Error saving catalog mapping: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to save catalog mapping: {str(e)}")


def _header_has_image(header) -> bool:
    """True when this HDU header describes a 2D (or higher) image with a real size."""
    try:
        naxis = int(header.get("NAXIS", 0) or 0)
        width = int(header.get("NAXIS1", 0) or 0)
        height = int(header.get("NAXIS2", 0) or 0)
    except Exception:
        return False
    if naxis < 2 or width <= 0 or height <= 0:
        return False
    xtension = str(header.get("XTENSION", "") or "").strip().upper()
    return xtension != "BINTABLE"


def _resolve_image_hdu_index(hdul, requested: int) -> int:
    """Use the requested HDU when it is an image. Otherwise open the SCI extension."""
    try:
        requested = int(requested)
    except Exception:
        requested = 0
    if 0 <= requested < len(hdul) and _header_has_image(hdul[requested].header):
        return requested
    fallback = None
    for index, hdu in enumerate(hdul):
        header = getattr(hdu, "header", None)
        if header is None or not _header_has_image(header):
            continue
        name = str(header.get("EXTNAME", "") or "").strip().upper()
        if name == "SCI":
            return index
        if fallback is None:
            fallback = index
    return fallback if fallback is not None else requested


def _safe_max_zoom_level(width, height, tile_size) -> int:
    try:
        span = max(int(width or 0), int(height or 0))
        tile = max(int(tile_size or 1), 1)
    except Exception:
        return 0
    if span <= 1:
        return 0
    try:
        level = int(np.ceil(np.log2(span / tile)))
    except Exception:
        return 0
    if not np.isfinite(level):
        return 0
    return max(0, level)


class SimpleTileGenerator:
    def __init__(self, fits_file_path, hdu_index=0, image_data=None):
        """Initialize simple tile generator with memory-mapped access."""
        self.fits_file_path = fits_file_path
        self.hdu_index = hdu_index
        self.tile_size = IMAGE_TILE_SIZE_PX
        self.overview_image = None
        self.overview_generated = False
        self.dynamic_range_calculated = False
        self.min_value = None
        self.max_value = None
        self.wcs = None
        self.color_map = 'grayscale'  # Default colormap
        self.scaling_function = 'linear'  # Default scaling function
        self.invert_colormap = False  # Default orientation for LUT lookups
        self._update_colormap_lut() # Initialize LUT
        self._overview_lock = threading.Lock() # Lock for overview generation
        self._dynamic_range_lock = threading.Lock() # DEFER: Lock for dynamic range calculation
        self._image_data_lock = threading.Lock() # Single-flight lock for lazy data load
        
        # Keep the FITS file open with memory mapping. Disable scaling to avoid costly I/O on Ceph
        def _is_ceph_storage(file_path):
            """Detect if we're on Ceph storage"""
            try:
                # Check mount points or file system type
                import subprocess
                result = subprocess.run(['df', '-T', file_path], capture_output=True, text=True)
                return 'ceph' in result.stdout.lower()
            except:
                return False
# In SimpleTileGenerator.__init__
        # use_memmap = not _is_ceph_storage(fits_file_path)
        print(f"Using memmap?!?!: False")
        self._hdul = fits.open(
            fits_file_path,
            memmap=True,
            lazy_load_hdus=True,
            do_not_scale_image_data=True
        )
        hdu = self._hdul[self.hdu_index] # Use self.hdu_index
        self.header = hdu.header 

        # Header-first sizing to avoid touching data on Ceph
        self.width = int(self.header.get('NAXIS1', 0))
        self.height = int(self.header.get('NAXIS2', 0))

        # Defer data access to first need
        self.image_data = None
        self._image_data_loaded = False
        if image_data is not None:
            self.image_data = image_data
            if getattr(self.image_data, "ndim", 0) > 2:
                if self.image_data.ndim == 3:
                    self.image_data = self.image_data[0, :, :]
                elif self.image_data.ndim == 4:
                    self.image_data = self.image_data[0, 0, :, :]
            self.height, self.width = self.image_data.shape[-2:]
            self._image_data_loaded = True

        # Optional: apply app-wide I/O optimization policy (deferred by default for Ceph)
        self.io_strategy = 'deferred'
        try:
            if os.getenv('FITS_OPTIMIZE_ON_INIT', '0') in ('1', 'true', 'True'):
                self.image_data, self.io_strategy = optimize_array_io(
                    self.image_data, self.height, self.width,
                    os.path.basename(self.fits_file_path), self.hdu_index
                )
        except Exception as e:
            logger.warning(f"[FITS I/O] Optimization skipped during init: {e}")
        
        # NOTE: Percentile calculation is deferred.
        
        # Calculate max zoom level (MUST REMAIN IN __init__)
        self.max_level = _safe_max_zoom_level(self.width, self.height, self.tile_size)
        
        # Get WCS if available (MUST REMAIN IN __init__)
        try:
            prepared_header = _prepare_jwst_header_for_wcs(hdu.header)
            self.wcs = WCS(prepared_header)
        except Exception as e:
            print(f"Error initializing WCS for {self.fits_file_path}:{self.hdu_index}. WCS may be invalid. Error: {e}")
            self.wcs = None
        
        logger.info(f"SimpleTileGenerator initialized: {self.width}x{self.height}, max_level: {self.max_level}. Dynamic range calculation deferred.")

    def _ensure_image_data_loaded(self):
        """Load image data lazily when first needed to avoid heavy I/O on Ceph during fast init."""
        if self._image_data_loaded:
            return
        # Single-flight: on slow storage (e.g. Colab Drive/FUSE) a burst of parallel
        # tile requests must not each trigger a full-file read at the same time.
        with self._image_data_lock:
            if self._image_data_loaded:
                return
            hdu = self._hdul[self.hdu_index]
            data = hdu.data
            if data is None:
                raise HTTPException(status_code=400, detail=f"No image data found in HDU {self.hdu_index}.")
            if getattr(data, "ndim", 0) > 2:
                if data.ndim == 3:
                    data = data[0, :, :]
                elif data.ndim == 4:
                    data = data[0, 0, :, :]
            # Apply pending flip if required
            if getattr(self, "_flip_required", False) and not getattr(self, "_flip_applied", False):
                try:
                    data = np.flipud(data)
                    setattr(self, "_flip_applied", True)
                except Exception:
                    pass
            # Optionally optimize access on first touch (promote memmap to RAM or warm page cache)
            if FITS_OPTIMIZE_ON_FIRST_ACCESS:
                try:
                    promoted, strategy = optimize_array_io(
                        data, int(hdu.header.get('NAXIS2', data.shape[-2])), int(hdu.header.get('NAXIS1', data.shape[-1])),
                        os.path.basename(self.fits_file_path), self.hdu_index
                    )
                    data = promoted
                    self.io_strategy = strategy
                except Exception:
                    pass
            elif FITS_WARMUP_ON_INIT and isinstance(data, np.memmap):
                try:
                    _ = float(np.sum(data[0:PAGECACHE_WARMUP_CHUNK_ROWS, :]))
                except Exception:
                    pass
            self.image_data = data
            self.height, self.width = self.image_data.shape[-2:]
            # Recompute max_level if width/height were unknown
            self.max_level = _safe_max_zoom_level(self.width, self.height, self.tile_size)
            self._image_data_loaded = True
    
    def _calculate_initial_dynamic_range(self):
        """Calculates and sets the initial dynamic range (min/max) with Ceph-friendly access."""
        self._ensure_image_data_loaded()
        current_image_data = self.image_data
        if not isinstance(current_image_data, np.ndarray) or current_image_data.size == 0:
            self.min_value, self.max_value = 0.0, 1.0
            return

        # Prefer a contiguous central window to minimize random reads on network storage
        if DYN_RANGE_STRATEGY == 'central':
            h, w = current_image_data.shape[-2], current_image_data.shape[-1]
            win = int(DYN_RANGE_CENTRAL_SIZE)
            win_h = min(h, win)
            win_w = min(w, win)
            cy = h // 2
            cx = w // 2
            y0 = max(0, cy - win_h // 2)
            x0 = max(0, cx - win_w // 2)
            y1 = y0 + win_h
            x1 = x0 + win_w
            sample = current_image_data[y0:y1, x0:x1]
        else:
            # Fallback to coarse strided sampling (still avoids full ravel on memmap)
            h, w = current_image_data.shape[-2], current_image_data.shape[-1]
            target_points = max(1, int(os.getenv('MAX_SAMPLE_POINTS_FOR_DYN_RANGE', '200')))
            ratio = max(1.0, (h * w) / float(target_points))
            stride = max(1, int(np.sqrt(ratio)))
            sample = current_image_data[0:h:stride, 0:w:stride]

        sample = np.nan_to_num(sample, nan=0.0, posinf=0.0, neginf=0.0)
        if sample.size == 0:
            self.min_value, self.max_value = 0.0, 1.0
            return
        vmin = float(np.percentile(sample, DYNAMIC_RANGE_PERCENTILES['q_min']))
        vmax = float(np.percentile(sample, DYNAMIC_RANGE_PERCENTILES['q_max']))
        if not np.isfinite(vmin) or not np.isfinite(vmax) or vmin >= vmax:
            vmin = float(np.min(sample))
            vmax = float(np.max(sample))
            if not np.isfinite(vmin) or not np.isfinite(vmax) or vmin > vmax:
                vmin, vmax = 0.0, 1.0
            elif vmin == vmax:
                # For constant images, use a centered window for neutral display
                vmin = vmin - 0.5
                vmax = vmin + 1.0
        self.min_value, self.max_value = vmin, vmax
    
    def ensure_dynamic_range_calculated(self):
        """Ensures the dynamic range is calculated, thread-safe."""
        if self.min_value is None or self.max_value is None: 
            with self._dynamic_range_lock:
                if self.min_value is None or self.max_value is None: 
                    print(f"Dynamic range for {self.fits_file_path}:{self.hdu_index} not calculated, calculating now...")
                    self._calculate_initial_dynamic_range()
                    print(f"Dynamic range for {self.fits_file_path}:{self.hdu_index} calculated.")
    
    def ensure_overview_generated(self):
        """Ensures the overview is generated, thread-safe."""
        # Do not force dynamic range calculation up-front on Ceph; overview computes its own vmin/vmax
        if self.overview_image is None: 
            with self._overview_lock:
                if self.overview_image is None: 
                    print(f"Overview for {self.fits_file_path}:{self.hdu_index} not found, generating...")
                    self.overview_image = self._generate_overview()
                    print(f"Overview for {self.fits_file_path}:{self.hdu_index} generated.")
                else:
                    print(f"Overview for {self.fits_file_path}:{self.hdu_index} was generated by another thread.")
        else:
            print(f"Overview for {self.fits_file_path}:{self.hdu_index} already generated.")
    
    def _generate_overview(self):
        """Generate a downsampled overview image for quick display."""
        try:
            # Ensure data is loaded lazily before slicing
            self._ensure_image_data_loaded()
            # Create a small overview (max 512x512)
            target_size = 512
            strategy = os.getenv('OVERVIEW_STRATEGY', 'central')  # 'central' | 'full'

            if strategy == 'central':
                # Read a single contiguous central window to avoid random I/O on Ceph
                win_size = int(os.getenv('OVERVIEW_CENTRAL_SIZE', '2048'))
                win_h = min(self.height, win_size)
                win_w = min(self.width, win_size)
                cy = self.height // 2
                cx = self.width // 2
                y0 = max(0, cy - win_h // 2)
                y1 = y0 + win_h
                x0 = max(0, cx - win_w // 2)
                x1 = x0 + win_w
                window = self.image_data[y0:y1, x0:x1]

                # Downsample the window to target_size using simple stride sampling (contiguous access)
                stride_y = max(1, window.shape[0] // target_size)
                stride_x = max(1, window.shape[1] // target_size)
                overview_data = window[0:window.shape[0]:stride_y, 0:window.shape[1]:stride_x]
                # Clamp to target dimensions if slightly oversized
                overview_data = overview_data[:target_size, :target_size]
            else:
                # Full-image strided decimation (may be slow on Ceph due to random I/O)
                scale = max(1, max(self.width, self.height) / target_size)
                overview_width = int(self.width / scale)
                overview_height = int(self.height / scale)
                if scale > 1:
                    stride_y = max(1, int(self.height / overview_height))
                    stride_x = max(1, int(self.width / overview_width))
                    overview_data = self.image_data[0:self.height:stride_y, 0:self.width:stride_x]
                    overview_data = overview_data[:overview_height, :overview_width]
                else:
                    overview_data = np.array(self.image_data)  # Small image, use as-is
            
            # Handle NaN and infinity values
            overview_data = np.nan_to_num(overview_data, nan=0, posinf=0, neginf=0)
            
            # Determine vmin/vmax
            vmin = self.min_value
            vmax = self.max_value
            if vmin is None or vmax is None or not np.isfinite([vmin, vmax]).all() or vmin >= vmax:
                vmin = float(np.nanmin(overview_data))
                vmax = float(np.nanmax(overview_data))
                if not np.isfinite(vmin) or not np.isfinite(vmax) or vmin >= vmax:
                    vmin, vmax = 0.0, 1.0

            # Vectorized normalization and scaling
            delta = float(vmax - vmin)
            if not np.isfinite(delta) or delta <= 0.0:
                # Neutral gray when no dynamic range
                norm = np.full_like(overview_data, 0.5, dtype=float)
            else:
                t = (np.clip(overview_data, vmin, vmax) - vmin) / delta
                sf = self.scaling_function
                if sf == 'logarithmic':
                    norm = np.log1p(LOG_STRETCH_K * t) / np.log1p(LOG_STRETCH_K)
                elif sf == 'sqrt':
                    norm = np.sqrt(t)
                elif sf == 'power':
                    norm = t ** POWER_GAMMA
                elif sf == 'asinh' and ASINH_BETA > 0:
                    norm = np.arcsinh(ASINH_BETA * t) / np.arcsinh(ASINH_BETA)
                else:
                    norm = t

            # Convert to 8-bit and apply LUT
            img_data_8bit = (np.clip(norm, 0, 1) * 255).astype(np.uint8)
            if getattr(self, "invert_colormap", False):
                img_data_8bit = 255 - img_data_8bit
            rgb_img_data = self.lut[img_data_8bit]
            
            # Create PNG with minimal compression for speed
            from PIL import Image
            img = Image.fromarray(rgb_img_data, 'RGB') # Ensure mode is RGB
            
            buffer = io.BytesIO()
            img.save(buffer, format='PNG', optimize=False, compress_level=0)
            return base64.b64encode(buffer.getvalue()).decode('utf-8')
            
        except Exception as e:
            logger.error(f"Error generating overview for {self.fits_file_path}: {e}", exc_info=True)
            self.overview_image = None
            self.overview_generated = False
            return None
    
    def get_tile_info(self):
        """Get tile information for the frontend."""
        self.ensure_dynamic_range_calculated() # Ensure min/max values are available
        
        bunit = self.header.get('BUNIT', None)

        # self.min_value and self.max_value are set by _calculate_initial_dynamic_range
        # and represent the initial display range (e.g., 0.5 to 99.5 percentile)
        initial_display_min = float(self.min_value) if self.min_value is not None else None
        initial_display_max = float(self.max_value) if self.max_value is not None else None

        return {
            "width": self.width, # Use attributes initialized in __init__
            "height": self.height, # Use attributes initialized in __init__
            "tileSize": self.tile_size,
            "maxLevel": self.max_level,
            "initial_display_min": initial_display_min, 
            "initial_display_max": initial_display_max, 
            "bunit": bunit,
            "color_map": self.color_map, # Correct attribute name
            "scaling_function": self.scaling_function, # Correct attribute name
            "invert_colormap": bool(self.invert_colormap)
            # data_min and data_max (overall true data range) are removed for now to fix the error.
            # If needed, these would require explicit calculation and storage in the generator.
        }

    def get_minimal_tile_info(self):
        """Return minimal tile info without triggering dynamic range (cpah-friendly)."""
        bunit = self.header.get('BUNIT', None)
        info = {
            "width": self.width,
            "height": self.height,
            "tileSize": self.tile_size,
            "maxLevel": self.max_level,
            "bunit": bunit,
            "color_map": self.color_map,
            "scaling_function": self.scaling_function,
            "invert_colormap": bool(self.invert_colormap)
        }
        try:
            datamin = self.header.get("DATAMIN", None)
            datamax = self.header.get("DATAMAX", None)
            if datamin is not None and datamax is not None:
                datamin = float(datamin)
                datamax = float(datamax)
                if np.isfinite(datamin) and np.isfinite(datamax) and datamin < datamax:
                    info["initial_display_min"] = datamin
                    info["initial_display_max"] = datamax
        except Exception:
            pass
        return info
    def get_tile(self, level, x, y):
        """Generate a tile at the specified level and coordinates."""
        # Ensure data is loaded lazily before slicing
        self._ensure_image_data_loaded()
        self.ensure_dynamic_range_calculated() # ADDED: Ensure min/max values are available for scaling
        try:
            # Calculate the scale for this level
            scale = 2 ** (self.max_level - level)
            
            # Calculate pixel coordinates in the original image
            start_x = x * self.tile_size * scale
            start_y = y * self.tile_size * scale
            
            # Check if the tile is out of bounds (top-left corner check)
            if start_x >= self.width or start_y >= self.height:
                # Create a blank tile as we are completely outside the image bounds
                # print(f"Tile ({level},{x},{y}) out of bounds (top-left corner).")
                # tile_data = np.zeros((self.tile_size, self.tile_size), dtype=self.image_data.dtype)
                # The normalization below will handle this by producing a black image.
                # To be safe, and ensure correct processing flow, let's return a PNG of a blank tile.
                img = Image.new('L', (self.tile_size, self.tile_size), color=0) # Black tile
                buffer = io.BytesIO()
                img.save(buffer, format='PNG', optimize=False, compress_level=0)
                return buffer.getvalue()

            # Handle full resolution (scale=1) and overzoom (scale<1)
            if scale <= 1:
                # Calculate the source region in the full-resolution image
                # start_x, start_y are pixel coordinates on the original image
                # corresponding to the top-left of the tile at the *current requested level*.
                
                # The dimensions of the source data to extract for this tile:
                src_region_width_on_image = self.tile_size * scale
                src_region_height_on_image = self.tile_size * scale

                # Actual end coordinates for reading from source, clamped to image dimensions
                read_start_x_exact = start_x
                read_start_y_exact = start_y
                read_end_x_exact = start_x + src_region_width_on_image
                read_end_y_exact = start_y + src_region_height_on_image

                # Integer pixel indices for slicing from self.image_data
                # Ensure start coordinates are within bounds before int conversion
                # Clamp read start/end to actual image dimensions to avoid invalid slices
                int_start_x = int(np.floor(max(0, read_start_x_exact)))
                int_start_y = int(np.floor(max(0, read_start_y_exact)))
                int_end_x = int(np.ceil(min(self.width, read_end_x_exact)))
                int_end_y = int(np.ceil(min(self.height, read_end_y_exact)))
                
                if int_start_x >= int_end_x or int_start_y >= int_end_y:
                    # This means the calculated slice has zero width or height,
                    # e.g., it's entirely off the image edge after clamping.
                    # print(f"Tile ({level},{x},{y}) resulted in empty slice after clamping.")
                    tile_data = np.zeros((self.tile_size, self.tile_size), dtype=self.image_data.dtype)
                else:
                    region_data = self.image_data[int_start_y:int_end_y, int_start_x:int_end_x]

                    if region_data.size == 0:
                        # print(f"Tile ({level},{x},{y}) extracted empty region_data.")
                        tile_data = np.zeros((self.tile_size, self.tile_size), dtype=self.image_data.dtype)
                    elif scale < 1:  # Overzooming: upscale the extracted region_data
                        # order=1 for bilinear. preserve_range is important.
                        tile_data = resize(region_data,
                                           (self.tile_size, self.tile_size),
                                           order=0,  # Changed to 0 for nearest-neighbor
                                           preserve_range=True, 
                                           anti_aliasing=False, # anti-aliasing not for upscaling or order < 2
                                           mode='constant', 
                                           cval=0)
                        tile_data = tile_data.astype(self.image_data.dtype)
                    elif region_data.shape[0] != self.tile_size or region_data.shape[1] != self.tile_size:
                        # Native resolution (scale=1) but tile is partial (at image edge)
                        # Pad to full tile_size
                        padded_data = np.zeros((self.tile_size, self.tile_size), dtype=region_data.dtype)
                        h, w = region_data.shape
                        padded_data[:h, :w] = region_data
                        tile_data = padded_data
                    else:
                        # Native resolution (scale=1) and full tile
                        tile_data = np.array(region_data) # Ensure it's a copy
            else:
                # Downsampled - use stride slicing for speed (scale > 1)
                region_start_x = x * self.tile_size * scale
                region_start_y = y * self.tile_size * scale
                region_end_x = min(region_start_x + self.tile_size * scale, self.width)
                region_end_y = min(region_start_y + self.tile_size * scale, self.height)

                stride = max(1, int(scale))

                y0, y1 = int(region_start_y), int(region_end_y)
                x0, x1 = int(region_start_x), int(region_end_x)

                sampled_region = self.image_data[y0:y1:stride, x0:x1:stride]

                if sampled_region.shape[0] < self.tile_size or sampled_region.shape[1] < self.tile_size:
                    padded = np.zeros((self.tile_size, self.tile_size), dtype=sampled_region.dtype)
                    padded[:sampled_region.shape[0], :sampled_region.shape[1]] = sampled_region
                    tile_data = padded
                else:
                    tile_data = sampled_region

            # Blank FITS regions are often NaN. Render them at the display floor instead of
            # as data value 0, which can be visibly colored when the stretch minimum is negative.
            tile_data = np.nan_to_num(tile_data, nan=self.min_value, posinf=self.max_value, neginf=self.min_value)

            # Normalize to 0-1 range using selected scaling function (vectorized)
            sf = self.scaling_function
            vmin, vmax = self.min_value, self.max_value

            delta = None if (vmin is None or vmax is None) else float(vmax - vmin)
            if delta is None or not np.isfinite(delta) or delta <= 0.0:
                normalized_tile_data = np.full((self.tile_size, self.tile_size), 0.5, dtype=float)
            else:
                clipped = np.clip(tile_data, vmin, vmax)
                t = (clipped - vmin) / delta

                if sf == 'logarithmic':
                    normalized_tile_data = np.log1p(LOG_STRETCH_K * t) / np.log1p(LOG_STRETCH_K)
                elif sf == 'sqrt':
                    normalized_tile_data = np.sqrt(t)
                elif sf == 'power':
                    normalized_tile_data = t ** POWER_GAMMA
                elif sf == 'asinh' and ASINH_BETA > 0:
                    normalized_tile_data = np.arcsinh(ASINH_BETA * t) / np.arcsinh(ASINH_BETA)
                else:
                    normalized_tile_data = t

            normalized_tile_data = np.clip(normalized_tile_data, 0, 1)

            # Convert to 8-bit image
            img_data_8bit = (normalized_tile_data * 255).astype(np.uint8)
            
            if getattr(self, "invert_colormap", False):
                img_data_8bit = 255 - img_data_8bit
            
            # Apply colormap using the LUT
            rgb_img_data = self.lut[img_data_8bit]
            
            # Create PNG with minimal compression for speed
            from PIL import Image
            img = Image.fromarray(rgb_img_data, 'RGB') # Ensure mode is RGB
            buffer = io.BytesIO()
            img.save(buffer, format='PNG', optimize=False, compress_level=0)
            return buffer.getvalue()
            
        except Exception as e:
            print(f"Error generating tile ({level},{x},{y}): {e}")
            return None
    def cleanup(self):
        """Clean up resources."""
        if hasattr(self, '_hdul'):
            try:
                self._hdul.close()
            except:
                pass
        if hasattr(self, 'image_data'):
            del self.image_data
        import gc
        gc.collect()
    
    def request_tiles(self, level, center_x, center_y, radius=2):
        """Simple tile request method for compatibility. 
        SimpleTileGenerator generates tiles on-demand, so this is just a placeholder."""
        print(f"Tile request: level={level}, center=({center_x},{center_y}), radius={radius}")
        return True  # Always successful since we generate on-demand
    def _update_colormap_lut(self):
        """Generate a Lookup Table (LUT) for the current colormap."""
        cmap_key = self.color_map if isinstance(self.color_map, str) else 'grayscale'
        color_map_func = COLOR_MAPS_PY.get(cmap_key, COLOR_MAPS_PY['grayscale'])
        if not callable(color_map_func):
            print(f"[colormap] Invalid or non-callable colormap '{self.color_map}', falling back to 'grayscale'")
            color_map_func = COLOR_MAPS_PY['grayscale']
        # Create a LUT: 256 entries, each with 3 (RGB) uint8 values
        self.lut = np.zeros((256, 3), dtype=np.uint8)
        for i in range(256):
            self.lut[i] = color_map_func(i)
        print(f"Colormap LUT updated for '{self.color_map}'")


class RGBTileGenerator:
    """Compose three independently scaled FITS channels into live RGB tiles."""

    CHANNELS = ("r", "g", "b", "c4", "c5")
    WCS_MISMATCH_PREFIX = "RGB_WCS_MISMATCH:"

    def __init__(self):
        self.tile_size = IMAGE_TILE_SIZE_PX
        self.channels = {name: None for name in self.CHANNELS}
        self.channel_meta = {name: {} for name in self.CHANNELS}
        self.base_channel = None
        self.channel_executor = ThreadPoolExecutor(max_workers=len(self.CHANNELS), thread_name_prefix="rgb-channel")
        self._cached_rgb_frame = None
        self._cached_rgb_frame_key = None

    def _max_level_for_dimensions(self, width, height):
        return max(0, int(np.ceil(np.log2(max(int(width), int(height)) / self.tile_size))))

    def _normalize_generator_tile_geometry(self, generator):
        if generator is None:
            return
        generator.tile_size = self.tile_size
        generator.max_level = self._max_level_for_dimensions(generator.width, generator.height)

    @staticmethod
    def _hdu_name_from_header(header, hdu_index):
        try:
            extname = header.get("EXTNAME")
            if extname is not None:
                label = str(extname).strip()
                if label:
                    return label
        except Exception:
            pass
        try:
            if int(hdu_index) == 0:
                return "PRIMARY"
        except Exception:
            pass
        return None

    def set_channel(self, channel, generator, filepath, hdu_index):
        channel = str(channel or "").lower()
        if channel not in self.CHANNELS:
            raise ValueError("RGB channel must be one of r, g, b, c4, c5")

        self._ensure_wcs_overlap_or_raise(generator, target_channel=channel)
        self._normalize_generator_tile_geometry(generator)
        if _is_colab_drive_path(getattr(generator, "fits_file_path", filepath)):
            self._ensure_colab_channel_range(generator)
        else:
            generator.ensure_dynamic_range_calculated()
        self._normalize_generator_tile_geometry(generator)
        previous_generator = self.channels.get(channel)
        previous_meta = dict(self.channel_meta.get(channel) or {})
        self.channels[channel] = generator
        self.channel_meta[channel] = {
            "filepath": filepath,
            "hdu": int(hdu_index),
            "hdu_name": self._hdu_name_from_header(generator.header, hdu_index),
            "width": int(generator.width),
            "height": int(generator.height),
            "bunit": generator.header.get("BUNIT"),
            "visible": bool(previous_meta.get("visible", True)),
        }
        self._invalidate_rgb_frame()
        if self.base_channel is None or self.channels.get(self.base_channel) is None:
            self.base_channel = channel
        # On Colab the channel lives on slow Drive/FUSE storage; start reading it into
        # RAM right away (channels warm in parallel) so the first RGB tiles don't each
        # have to wait on a Drive read.
        if _NELOURA_IS_COLAB or _is_colab_drive_path(getattr(generator, "fits_file_path", filepath)):
            try:
                self.channel_executor.submit(generator._ensure_image_data_loaded)
            except Exception:
                pass
        if previous_generator is not None and previous_generator is not generator:
            try:
                previous_generator.cleanup()
            except Exception:
                pass

    def _ensure_colab_channel_range(self, generator):
        if generator is None or (generator.min_value is not None and generator.max_value is not None):
            return
        vmin, vmax = _header_initial_display_range(generator.header)
        if vmin is None or vmax is None:
            try:
                hdu = generator._hdul[generator.hdu_index]
                vmin, vmax = _sample_display_range_from_hdu(hdu, int(generator.width), int(generator.height))
            except Exception:
                vmin, vmax = None, None
        if vmin is None or vmax is None:
            vmin, vmax = 0.0, 1.0
        generator.min_value = float(vmin)
        generator.max_value = float(vmax)
        generator.dynamic_range_calculated = True

    def _channel_sample_for_stats(self, gen):
        if gen is None:
            return None
        if _is_colab_drive_path(getattr(gen, "fits_file_path", "")):
            try:
                hdu = gen._hdul[gen.hdu_index]
                data = hdu.data
                if data is None:
                    return None
                if getattr(data, "ndim", 0) > 2:
                    if data.ndim == 3:
                        data = data[0, :, :]
                    elif data.ndim == 4:
                        data = data[0, 0, :, :]
                    else:
                        data = data.reshape((-1, int(gen.height), int(gen.width)))[0]
                win = int(os.getenv("COLAB_DRIVE_RGB_HISTOGRAM_SAMPLE_SIZE", "512"))
                h = int(getattr(gen, "height", 0) or data.shape[-2])
                w = int(getattr(gen, "width", 0) or data.shape[-1])
                win_h = max(1, min(h, win))
                win_w = max(1, min(w, win))
                y0 = max(0, h // 2 - win_h // 2)
                x0 = max(0, w // 2 - win_w // 2)
                return np.asarray(data[y0:y0 + win_h, x0:x0 + win_w])
            except Exception:
                return None
        gen._ensure_image_data_loaded()
        data_arr = np.asarray(gen.image_data)
        if data_arr.size > MAX_POINTS_FOR_FULL_HISTOGRAM and data_arr.ndim >= 2:
            ratio = data_arr.size / MAX_POINTS_FOR_FULL_HISTOGRAM
            stride = max(1, int(np.sqrt(ratio)))
            return data_arr[::stride, ::stride]
        return data_arr

    def _loaded_generators(self):
        return [gen for gen in self.channels.values() if gen is not None]

    def _channel_footprint_score(self, channel):
        gen = self.channels.get(channel)
        if gen is None:
            return -1.0
        pixel_area = float(max(0, int(gen.width)) * max(0, int(gen.height)))
        try:
            if gen.wcs is not None:
                scales = proj_plane_pixel_scales(gen.wcs)
                scales = np.asarray(scales, dtype=float)
                if scales.size >= 2 and np.all(np.isfinite(scales[:2])) and np.all(scales[:2] > 0):
                    return pixel_area * float(abs(scales[0] * scales[1]))
        except Exception:
            pass
        return pixel_area

    def _invalidate_rgb_frame(self):
        self._cached_rgb_frame = None
        self._cached_rgb_frame_key = None

    def _celestial_wcs(self, gen):
        wcs = getattr(gen, "wcs", None) if gen is not None else None
        if wcs is None:
            return None
        try:
            if int(getattr(wcs, "naxis", 2) or 2) > 2:
                celestial = getattr(wcs, "celestial", None)
                if celestial is not None:
                    return celestial
        except Exception:
            pass
        return wcs

    def _base_channel(self):
        if self.base_channel in self.CHANNELS and self.channels.get(self.base_channel) is not None:
            return self.base_channel
        loaded = [name for name in self.CHANNELS if self.channels.get(name) is not None]
        self.base_channel = loaded[0] if loaded else None
        return self.base_channel

    def _base_generator(self):
        base_channel = self._base_channel()
        return self.channels.get(base_channel) if base_channel else None

    def _loaded_channel_items(self):
        return [(name, self.channels.get(name)) for name in self.CHANNELS if self.channels.get(name) is not None]

    def _visible_channel_items(self):
        return [
            (name, self.channels.get(name))
            for name in self.CHANNELS
            if self.channels.get(name) is not None
            and bool((self.channel_meta.get(name) or {}).get("visible", True))
        ]

    def _wcs_overlap_fraction(self, src_gen, dst_gen, sample_count=11):
        """Approximate source footprint overlap in destination image space."""
        if src_gen is None or dst_gen is None or src_gen.wcs is None or dst_gen.wcs is None:
            return None
        try:
            x_edge = np.linspace(-0.5, float(src_gen.width) - 0.5, sample_count)
            y_edge = np.linspace(-0.5, float(src_gen.height) - 0.5, sample_count)
            sx = np.concatenate([
                x_edge,
                x_edge,
                np.full(sample_count, -0.5),
                np.full(sample_count, float(src_gen.width) - 0.5),
            ])
            sy = np.concatenate([
                np.full(sample_count, -0.5),
                np.full(sample_count, float(src_gen.height) - 0.5),
                y_edge,
                y_edge,
            ])
            src_wcs_x, src_wcs_y = self._display_to_wcs_pixels(src_gen, sx, sy)
            world = src_gen.wcs.all_pix2world(src_wcs_x, src_wcs_y, 0)
            dst_wcs_x, dst_wcs_y = dst_gen.wcs.all_world2pix(world[0], world[1], 0)
            dx, dy = self._wcs_to_display_pixels(dst_gen, dst_wcs_x, dst_wcs_y)
            finite = np.isfinite(dx) & np.isfinite(dy)
            if not np.any(finite):
                return 0.0
            dx = np.asarray(dx)[finite]
            dy = np.asarray(dy)[finite]
            inside = (
                (dx >= -0.5) & (dx <= float(dst_gen.width) - 0.5) &
                (dy >= -0.5) & (dy <= float(dst_gen.height) - 0.5)
            )
            return float(np.count_nonzero(inside)) / float(dx.size)
        except Exception:
            return None

    def _ensure_wcs_overlap_or_raise(self, candidate_gen, target_channel=None):
        """
        Reject channels that are clearly from a different sky field.
        Requires a minimal WCS-overlap with at least one already loaded WCS channel.
        """
        if candidate_gen is None or candidate_gen.wcs is None:
            return
        target_channel = str(target_channel or "").lower()
        loaded_with_wcs = [
            gen for name, gen in self._loaded_channel_items()
            if gen is not None and gen.wcs is not None and name != target_channel
        ]
        if not loaded_with_wcs:
            return
        min_required_fraction = 0.01
        for gen in loaded_with_wcs:
            fwd = self._wcs_overlap_fraction(candidate_gen, gen)
            rev = self._wcs_overlap_fraction(gen, candidate_gen)
            if (fwd is not None and fwd >= min_required_fraction) or (rev is not None and rev >= min_required_fraction):
                return
        raise ValueError(
            f"{self.WCS_MISMATCH_PREFIX} Selected FITS appears to target a different sky area "
            f"(no meaningful WCS overlap with current RGB channels)."
        )

    def _rgb_frame(self):
        visible = self._visible_channel_items()
        loaded = self._loaded_channel_items()
        cache_key = (
            tuple(
                (
                    name,
                    id(gen),
                    int(getattr(gen, "width", 0) or 0),
                    int(getattr(gen, "height", 0) or 0),
                    bool(getattr(gen, "wcs", None) is not None),
                    bool((self.channel_meta.get(name) or {}).get("visible", True)),
                )
                for name, gen in loaded
            ),
            self.base_channel,
        )
        if cache_key == getattr(self, "_cached_rgb_frame_key", None) and getattr(self, "_cached_rgb_frame", None) is not None:
            return self._cached_rgb_frame
        frame_channels = visible if visible else loaded
        if not frame_channels:
            self._cached_rgb_frame_key = cache_key
            self._cached_rgb_frame = None
            return None

        base_channel = self._base_channel()
        if base_channel not in [name for name, _ in frame_channels]:
            base_channel = frame_channels[0][0]
        base = self.channels.get(base_channel) if base_channel else None
        if base is None:
            self._cached_rgb_frame_key = cache_key
            self._cached_rgb_frame = None
            return None

        frame = {
            "base_channel": base_channel,
            "base": base,
            "width": int(base.width),
            "height": int(base.height),
            "max_level": self._max_level_for_dimensions(base.width, base.height),
            "offset_x": 0.0,
            "offset_y": 0.0,
            "use_wcs_union": False,
        }

        if len(frame_channels) <= 1:
            self._cached_rgb_frame_key = cache_key
            self._cached_rgb_frame = frame
            return frame
        if any(self._celestial_wcs(gen) is None for _, gen in frame_channels) or self._celestial_wcs(base) is None:
            self._cached_rgb_frame_key = cache_key
            self._cached_rgb_frame = frame
            return frame

        xs = []
        ys = []
        try:
            base_wcs = self._celestial_wcs(base)
            for _, gen in frame_channels:
                gen_wcs = self._celestial_wcs(gen)
                sample_count = 17
                x_edge = np.linspace(-0.5, float(gen.width) - 0.5, sample_count)
                y_edge = np.linspace(-0.5, float(gen.height) - 0.5, sample_count)
                edge_x = np.concatenate([
                    x_edge,
                    x_edge,
                    np.full(sample_count, -0.5),
                    np.full(sample_count, float(gen.width) - 0.5),
                ])
                edge_y = np.concatenate([
                    np.full(sample_count, -0.5),
                    np.full(sample_count, float(gen.height) - 0.5),
                    y_edge,
                    y_edge,
                ])
                gen_wcs_x, gen_wcs_y = self._display_to_wcs_pixels(gen, edge_x, edge_y)
                world = gen_wcs.all_pix2world(gen_wcs_x, gen_wcs_y, 0)
                try:
                    base_pix = base_wcs.all_world2pix(world[0], world[1], 0, quiet=True)
                except TypeError:
                    base_pix = base_wcs.all_world2pix(world[0], world[1], 0)
                base_display_x, base_display_y = self._wcs_to_display_pixels(base, base_pix[0], base_pix[1])
                finite = np.isfinite(base_display_x) & np.isfinite(base_display_y)
                if np.any(finite):
                    xs.extend(np.asarray(base_display_x)[finite].tolist())
                    ys.extend(np.asarray(base_display_y)[finite].tolist())
        except Exception as exc:
            logger.debug("RGB WCS union frame failed; using base channel canvas: %s", exc)
            self._cached_rgb_frame_key = cache_key
            self._cached_rgb_frame = frame
            return frame

        if not xs or not ys:
            self._cached_rgb_frame_key = cache_key
            self._cached_rgb_frame = frame
            return frame

        pad = 2.0
        min_x = float(np.floor(np.min(xs) - pad))
        max_x = float(np.ceil(np.max(xs) + pad))
        min_y = float(np.floor(np.min(ys) - pad))
        max_y = float(np.ceil(np.max(ys) + pad))
        width = max(1, int(np.ceil(max_x - min_x + 1.0)))
        height = max(1, int(np.ceil(max_y - min_y + 1.0)))
        frame.update({
            "width": width,
            "height": height,
            "max_level": max(0, int(np.ceil(np.log2(max(width, height) / self.tile_size)))),
            "offset_x": min_x,
            "offset_y": min_y,
            "use_wcs_union": True,
        })
        self._cached_rgb_frame_key = cache_key
        self._cached_rgb_frame = frame
        return frame

    def clear_except(self, keep_channel):
        keep_channel = str(keep_channel or "").lower()
        for name, gen in list(self.channels.items()):
            if name == keep_channel:
                continue
            if gen is not None:
                try:
                    gen.cleanup()
                except Exception:
                    pass
            self.channels[name] = None
            self.channel_meta[name] = {}
        if keep_channel not in self.CHANNELS or self.channels.get(self.base_channel) is None:
            self.base_channel = keep_channel if keep_channel in self.CHANNELS and self.channels.get(keep_channel) is not None else None
        self._invalidate_rgb_frame()

    def cleanup(self):
        self._invalidate_rgb_frame()
        for gen in list(self.channels.values()):
            if gen is not None:
                try:
                    gen.cleanup()
                except Exception:
                    pass
        try:
            self.channel_executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass

    def _validate_same_grid(self):
        loaded = self._loaded_generators()
        if not loaded:
            return
        width = int(loaded[0].width)
        height = int(loaded[0].height)
        for gen in loaded[1:]:
            if int(gen.width) != width or int(gen.height) != height:
                raise ValueError(
                    "RGB channels must have identical pixel dimensions. "
                    "Regridding is intentionally not performed."
                )

    def update_channel(self, channel, settings):
        channel = str(channel or "").lower()
        if channel not in self.CHANNELS:
            raise ValueError("RGB channel must be one of r, g, b, c4, c5")
        gen = self.channels.get(channel)
        if gen is None:
            raise ValueError(f"No file loaded for channel {channel.upper()}")

        if "min_value" in settings and settings["min_value"] is not None:
            gen.min_value = float(settings["min_value"])
        if "max_value" in settings and settings["max_value"] is not None:
            gen.max_value = float(settings["max_value"])
        if "color_map" in settings and settings["color_map"] is not None:
            resolved = resolve_color_map_key(str(settings["color_map"])) or "grayscale"
            if gen.color_map != resolved:
                gen.color_map = resolved
                gen._update_colormap_lut()
        if "scaling_function" in settings and settings["scaling_function"] is not None:
            gen.scaling_function = str(settings["scaling_function"])
        if "invert_colormap" in settings:
            gen.invert_colormap = bool(settings["invert_colormap"])
        if "visible" in settings:
            meta = self.channel_meta.setdefault(channel, {})
            meta["visible"] = bool(settings["visible"])
            self._invalidate_rgb_frame()

    def get_tile_info(self):
        frame = self._rgb_frame()
        if frame is None:
            raise ValueError("No RGB channels are loaded")
        base = frame["base"]
        info = base.get_minimal_tile_info()
        info["width"] = int(frame["width"])
        info["height"] = int(frame["height"])
        info["tileSize"] = int(self.tile_size)
        info["maxLevel"] = int(frame["max_level"])
        info["minLevel"] = 0
        info["rgb_wcs_union"] = bool(frame.get("use_wcs_union"))
        info["rgb_wcs_offset_x"] = float(frame.get("offset_x", 0.0))
        info["rgb_wcs_offset_y"] = float(frame.get("offset_y", 0.0))
        info["flip_y"] = bool(getattr(base, "_flip_required", False))
        base_channel = frame["base_channel"]
        if base_channel:
            base_meta = self.channel_meta.get(base_channel) or {}
            info["filepath"] = base_meta.get("filepath")
            info["hdu"] = base_meta.get("hdu")
            info["base_channel"] = base_channel
        info["channels"] = {}
        for name in self.CHANNELS:
            gen = self.channels.get(name)
            meta = dict(self.channel_meta.get(name) or {})
            if gen is not None:
                if _is_colab_drive_path(getattr(gen, "fits_file_path", "")):
                    self._ensure_colab_channel_range(gen)
                else:
                    gen.ensure_dynamic_range_calculated()
                meta.update({
                    "loaded": True,
                    "initial_display_min": float(gen.min_value) if gen.min_value is not None else None,
                    "initial_display_max": float(gen.max_value) if gen.max_value is not None else None,
                    "color_map": gen.color_map,
                    "scaling_function": gen.scaling_function,
                    "invert_colormap": bool(gen.invert_colormap),
                    "visible": bool(meta.get("visible", True)),
                    "bunit": meta.get("bunit") or gen.header.get("BUNIT"),
                })
            else:
                meta["loaded"] = False
            info["channels"][name] = meta
        return info

    def _normalized_rgb_tile(self, gen, tile_data):
        finite_mask = np.isfinite(tile_data)
        tile_data = np.nan_to_num(tile_data, nan=gen.min_value, posinf=gen.max_value, neginf=gen.min_value)
        vmin, vmax = gen.min_value, gen.max_value
        delta = None if (vmin is None or vmax is None) else float(vmax - vmin)
        if delta is None or not np.isfinite(delta) or delta <= 0.0:
            norm = np.full((self.tile_size, self.tile_size), 0.5, dtype=float)
        else:
            clipped = np.clip(tile_data, vmin, vmax)
            t = (clipped - vmin) / delta
            sf = gen.scaling_function
            if sf == 'logarithmic':
                norm = np.log1p(LOG_STRETCH_K * t) / np.log1p(LOG_STRETCH_K)
            elif sf == 'sqrt':
                norm = np.sqrt(t)
            elif sf == 'power':
                norm = t ** POWER_GAMMA
            elif sf == 'asinh' and ASINH_BETA > 0:
                norm = np.arcsinh(ASINH_BETA * t) / np.arcsinh(ASINH_BETA)
            else:
                norm = t
        img_data_8bit = (np.clip(norm, 0, 1) * 255).astype(np.uint8)
        if getattr(gen, "invert_colormap", False):
            img_data_8bit = 255 - img_data_8bit
        rgb = np.asarray(gen.lut[img_data_8bit], dtype=np.uint16)
        rgb[~finite_mask] = 0
        return rgb

    def _source_array_for_tile(self, gen):
        # Promote the channel into RAM once (single-flight inside the generator) and
        # serve every tile from memory. The Colab Drive path previously read straight
        # from the memmap on each tile, so low-zoom tiles re-read the whole file through
        # slow Drive/FUSE storage on every request, per channel.
        gen._ensure_image_data_loaded()
        if _is_colab_drive_path(getattr(gen, "fits_file_path", "")):
            self._ensure_colab_channel_range(gen)
        else:
            gen.ensure_dynamic_range_calculated()
        return gen.image_data

    def _extract_direct_tile_data(self, gen, level, x, y, width=None, height=None):
        data = self._source_array_for_tile(gen)
        if data is None:
            return np.full((self.tile_size, self.tile_size), np.nan, dtype=float)
        width = int(width or gen.width)
        height = int(height or gen.height)
        scale = 2 ** (int(gen.max_level) - int(level))
        start_x = int(x * self.tile_size * scale)
        start_y = int(y * self.tile_size * scale)
        if start_x >= width or start_y >= height:
            return np.full((self.tile_size, self.tile_size), np.nan, dtype=float)

        end_x = int(min(start_x + self.tile_size * scale, width))
        end_y = int(min(start_y + self.tile_size * scale, height))
        if start_x >= end_x or start_y >= end_y:
            return np.full((self.tile_size, self.tile_size), np.nan, dtype=float)

        # image_data is already flipped (when required) by _ensure_image_data_loaded,
        # so the tile reader must not flip again.
        flip_y = False
        src_y0, src_y1 = start_y, end_y

        tile_data = np.full((self.tile_size, self.tile_size), np.nan, dtype=float)
        if scale <= 1:
            region = np.asarray(data[src_y0:src_y1, start_x:end_x])
            if flip_y:
                region = np.flipud(region)
            if scale < 1 and region.size:
                region = resize(
                    region,
                    (self.tile_size, self.tile_size),
                    order=0,
                    preserve_range=True,
                    anti_aliasing=False,
                    mode='constant',
                    cval=np.nan
                )
            if region.size:
                h, w = region.shape[:2]
                tile_data[:min(h, self.tile_size), :min(w, self.tile_size)] = region[:self.tile_size, :self.tile_size]
        else:
            stride = max(1, int(scale))
            sampled = np.asarray(data[src_y0:src_y1:stride, start_x:end_x:stride])
            if flip_y:
                sampled = np.flipud(sampled)
            if sampled.size:
                h, w = sampled.shape[:2]
                tile_data[:min(h, self.tile_size), :min(w, self.tile_size)] = sampled[:self.tile_size, :self.tile_size]
        return tile_data

    def _display_to_wcs_pixels(self, gen, x_pixels, y_pixels):
        x_arr = np.asarray(x_pixels, dtype=float)
        y_arr = np.asarray(y_pixels, dtype=float)
        if getattr(gen, "_flip_required", False):
            y_arr = (float(gen.height) - 1.0) - y_arr
        return x_arr, y_arr

    def _wcs_to_display_pixels(self, gen, x_pixels, y_pixels):
        x_arr = np.asarray(x_pixels, dtype=float)
        y_arr = np.asarray(y_pixels, dtype=float)
        if getattr(gen, "_flip_required", False):
            y_arr = (float(gen.height) - 1.0) - y_arr
        return x_arr, y_arr

    def _empty_channel_tile(self):
        return np.zeros((self.tile_size, self.tile_size, 3), dtype=np.uint8)

    def _world_to_pixel(self, wcs, ra, dec):
        try:
            return wcs.all_world2pix(ra, dec, 0, quiet=True)
        except TypeError:
            return wcs.all_world2pix(ra, dec, 0)

    def _render_base_union_tile(self, gen, frame, level, x, y):
        """Slice the base channel in union-canvas space without a WCS round-trip.

        Mixing ALMA SIN with HST/JWST SIP used to resample the base through WCS.
        A single non-finite probe then blacked out the whole RGB tile on zoom-in.
        """
        data = self._source_array_for_tile(gen)
        if data is None:
            return self._empty_channel_tile()
        T = int(self.tile_size)
        scale = float(2 ** (int(frame["max_level"]) - int(level)))
        x0 = float(frame.get("offset_x", 0.0)) + float(x) * T * scale
        y0 = float(frame.get("offset_y", 0.0)) + float(y) * T * scale
        width = int(gen.width)
        height = int(gen.height)
        img_arr = np.asarray(data)
        tile_data = np.full((T, T), np.nan, dtype=float)

        if abs(scale - 1.0) < 1e-9:
            ix0 = int(np.floor(x0 + 1e-9))
            iy0 = int(np.floor(y0 + 1e-9))
            src_x0 = max(0, ix0)
            src_y0 = max(0, iy0)
            src_x1 = min(width, ix0 + T)
            src_y1 = min(height, iy0 + T)
            if src_x0 < src_x1 and src_y0 < src_y1:
                region = np.asarray(img_arr[src_y0:src_y1, src_x0:src_x1], dtype=float)
                h, w = region.shape[:2]
                dst_y0 = src_y0 - iy0
                dst_x0 = src_x0 - ix0
                tile_data[dst_y0:dst_y0 + h, dst_x0:dst_x0 + w] = region
            return self._normalized_rgb_tile(gen, tile_data)

        all_col, all_row = np.meshgrid(np.arange(T, dtype=float), np.arange(T, dtype=float))
        ix = np.rint(x0 + all_col.ravel() * scale).astype(np.int64)
        iy = np.rint(y0 + all_row.ravel() * scale).astype(np.int64)
        valid = (ix >= 0) & (ix < width) & (iy >= 0) & (iy < height)
        out = np.full(T * T, np.nan, dtype=float)
        if np.any(valid):
            out[valid] = np.asarray(img_arr[iy[valid], ix[valid]], dtype=float)
        return self._normalized_rgb_tile(gen, out.reshape(T, T))

    def _render_channel_tile_wcs(self, gen, frame, level, x, y):
        base = frame["base"]
        if gen is None:
            return self._empty_channel_tile()
        if gen is base:
            if frame.get("use_wcs_union"):
                return self._render_base_union_tile(gen, frame, level, x, y)
            return self._render_channel_tile_scaled(gen, base, level, x, y)
        base_wcs = self._celestial_wcs(base)
        gen_wcs = self._celestial_wcs(gen)
        if base_wcs is None or gen_wcs is None:
            return None
        try:
            gen._ensure_image_data_loaded()
            gen.ensure_dynamic_range_calculated()
            base_scale = 2 ** (int(frame["max_level"]) - int(level))
            T = self.tile_size

            # Sample a 3x3 grid of probe points (9 pts) instead of all T*T pixels.
            # For any reasonable projection, the WCS mapping over a 256px tile is
            # locally affine to sub-pixel accuracy, so we fit an affine and apply it.
            steps = np.array([0.0, 0.5, 1.0])
            probe_col, probe_row = np.meshgrid(steps * (T - 1), steps * (T - 1))  # shape (3,3)
            probe_col = probe_col.ravel()   # x within tile  (9,)
            probe_row = probe_row.ravel()   # y within tile  (9,)

            base_display_x = float(frame.get("offset_x", 0.0)) + (x * T + probe_col + 0.5) * base_scale - 0.5
            base_display_y = float(frame.get("offset_y", 0.0)) + (y * T + probe_row + 0.5) * base_scale - 0.5
            base_wcs_x, base_wcs_y = self._display_to_wcs_pixels(base, base_display_x, base_display_y)

            world = base_wcs.all_pix2world(base_wcs_x, base_wcs_y, 0)
            tgt_pix = self._world_to_pixel(gen_wcs, world[0], world[1])
            tgt_x, tgt_y = self._wcs_to_display_pixels(gen, tgt_pix[0], tgt_pix[1])
            tgt_x = np.asarray(tgt_x, dtype=float)
            tgt_y = np.asarray(tgt_y, dtype=float)

            # ALMA SIN (and SIP edges) often make a corner probe non-finite.
            # Fit on the finite probes instead of aborting the whole tile.
            finite = np.isfinite(tgt_x) & np.isfinite(tgt_y)
            n_finite = int(np.count_nonzero(finite))
            if n_finite < 3:
                raise ValueError("Too few finite WCS probe values; cannot fit affine")

            A_src = np.column_stack([
                probe_col[finite],
                probe_row[finite],
                np.ones(n_finite),
            ])
            cx, _, _, _ = np.linalg.lstsq(A_src, tgt_x[finite], rcond=None)
            cy, _, _, _ = np.linalg.lstsq(A_src, tgt_y[finite], rcond=None)

            all_col, all_row = np.meshgrid(np.arange(T, dtype=float), np.arange(T, dtype=float))
            all_col = all_col.ravel()
            all_row = all_row.ravel()
            src_x = cx[0] * all_col + cx[1] * all_row + cx[2]
            src_y = cy[0] * all_col + cy[1] * all_row + cy[2]

            width = int(gen.width)
            height = int(gen.height)
            ix = np.rint(src_x).astype(np.int64)
            iy = np.rint(src_y).astype(np.int64)
            valid = (
                np.isfinite(src_x) & np.isfinite(src_y) &
                (ix >= 0) & (ix < width) &
                (iy >= 0) & (iy < height)
            )
            tile_data = np.full(T * T, np.nan, dtype=float)
            if np.any(valid):
                img_arr = np.asarray(gen.image_data)
                tile_data[valid] = img_arr[iy[valid], ix[valid]]
            tile_data = tile_data.reshape(T, T)
            return self._normalized_rgb_tile(gen, tile_data)
        except Exception as exc:
            logger.debug("RGB WCS tile alignment failed; leaving channel empty: %s", exc)
            return None

    def _render_channel_tile_scaled(self, gen, base, level, x, y):
        if gen is base:
            return self._normalized_rgb_tile(gen, self._extract_direct_tile_data(gen, level, x, y))

        gen._ensure_image_data_loaded()
        if _is_colab_drive_path(getattr(gen, "fits_file_path", "")):
            self._ensure_colab_channel_range(gen)
        else:
            gen.ensure_dynamic_range_calculated()
        base_scale = 2 ** (int(base.max_level) - int(level))

        base_x0 = x * self.tile_size * base_scale
        base_y0 = y * self.tile_size * base_scale
        base_x1 = base_x0 + self.tile_size * base_scale
        base_y1 = base_y0 + self.tile_size * base_scale

        x_ratio = float(gen.width) / float(base.width) if base.width else 1.0
        y_ratio = float(gen.height) / float(base.height) if base.height else 1.0
        src_x0 = base_x0 * x_ratio
        src_y0 = base_y0 * y_ratio
        src_x1 = base_x1 * x_ratio
        src_y1 = base_y1 * y_ratio

        ix0 = int(np.floor(max(0, src_x0)))
        iy0 = int(np.floor(max(0, src_y0)))
        ix1 = int(np.ceil(min(gen.width, src_x1)))
        iy1 = int(np.ceil(min(gen.height, src_y1)))

        if ix0 >= ix1 or iy0 >= iy1:
            tile_data = np.full((self.tile_size, self.tile_size), np.nan, dtype=float)
        else:
            region = np.asarray(gen.image_data[iy0:iy1, ix0:ix1])
            if region.size == 0:
                tile_data = np.full((self.tile_size, self.tile_size), np.nan, dtype=float)
            else:
                tile_data = resize(
                    region,
                    (self.tile_size, self.tile_size),
                    order=0,
                    preserve_range=True,
                    anti_aliasing=False,
                    mode='constant',
                    cval=np.nan
                )
        return self._normalized_rgb_tile(gen, tile_data)

    def _render_channel_tile(self, gen, frame, level, x, y):
        if gen is None:
            return self._empty_channel_tile()
        base = frame["base"]
        if gen is base and not frame.get("use_wcs_union"):
            return self._render_channel_tile_scaled(gen, base, level, x, y)
        aligned = self._render_channel_tile_wcs(gen, frame, level, x, y)
        if aligned is not None:
            return aligned
        if gen is base:
            if frame.get("use_wcs_union"):
                return self._render_base_union_tile(gen, frame, level, x, y)
            return self._render_channel_tile_scaled(gen, base, level, x, y)
        return self._empty_channel_tile()

    def get_tile(self, level, x, y):
        frame = self._rgb_frame()
        if frame is None:
            return None
        active = [
            (name, self.channels[name])
            for name in self.CHANNELS
            if self.channels.get(name) is not None
            and bool((self.channel_meta.get(name) or {}).get("visible", True))
        ]
        if not active:
            return None

        def _render(name_gen):
            try:
                return self._render_channel_tile(name_gen[1], frame, level, x, y)
            except Exception as exc:
                logger.debug("RGB channel tile failed (%s): %s", name_gen[0], exc)
                return self._empty_channel_tile()

        results = list(self.channel_executor.map(_render, active))

        composed = np.zeros((self.tile_size, self.tile_size, 3), dtype=np.uint16)
        for r in results:
            if r is None:
                continue
            composed += r
        composed = np.clip(composed, 0, 255).astype(np.uint8)
        img = Image.fromarray(composed, "RGB")
        buffer = io.BytesIO()
        img.save(buffer, format="PNG", optimize=False, compress_level=0)
        return buffer.getvalue()

    def channel_histogram(self, channel, bins=256, min_val=None, max_val=None):
        channel = str(channel or "").lower()
        if channel not in self.CHANNELS:
            raise ValueError("RGB channel must be one of r, g, b, c4, c5")
        gen = self.channels.get(channel)
        if gen is None:
            raise ValueError(f"No file loaded for channel {channel.upper()}")
        sampled_arr = self._channel_sample_for_stats(gen)
        if sampled_arr is None:
            raise ValueError("Channel image has no pixels")
        sample = sampled_arr[np.isfinite(sampled_arr)]
        if sample.size == 0:
            raise ValueError("Channel image has no finite pixels")
        lo = float(min_val) if min_val is not None else float(np.min(sample))
        hi = float(max_val) if max_val is not None else float(np.max(sample))
        if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
            lo = float(np.min(sample))
            hi = float(np.max(sample))
        counts, edges = np.histogram(sample, bins=max(8, min(int(bins), 4096)), range=(lo, hi))
        return {
            "counts": counts.astype(int).tolist(),
            "bin_edges": [float(v) for v in edges],
            "data_min": float(np.min(sample)),
            "data_max": float(np.max(sample)),
        }


class SegmentTileGenerator:
    """Generate colored tiles for segmentation overlays."""

    def __init__(self, fits_file_path: str, hdu_index: int = 0):
        self.fits_file_path = fits_file_path
        self.hdu_index = hdu_index
        self.tile_size = IMAGE_TILE_SIZE_PX
        self._hdul = fits.open(
            fits_file_path,
            memmap=True,
            lazy_load_hdus=True,
            do_not_scale_image_data=True
        )
        hdu = self._hdul[self.hdu_index]
        self.header = hdu.header
        self.width = int(self.header.get('NAXIS1', 0))
        self.height = int(self.header.get('NAXIS2', 0))
        if not self.width or not self.height:
            data = hdu.data
            if data is not None and getattr(data, "ndim", 0) >= 2:
                self.height, self.width = data.shape[-2:]
        self.max_level = max(0, int(np.ceil(np.log2(max(self.width, self.height) / self.tile_size)))) if (self.width and self.height) else 0
        self.image_data = None
        self._image_data_loaded = False
        self._load_lock = threading.Lock()
        self._palette = {}
        self.color_map = SEGMENT_DEFAULT_COLOR_MAP
        self._label_min = None
        self._label_max = None
        flip_y, _, _ = analyze_wcs_orientation(self.header, None)
        self.flip_required = bool(flip_y)
        self._flip_applied = False
        self.set_color_map(SEGMENT_DEFAULT_COLOR_MAP)

    def _ensure_image_data_loaded(self):
        if self._image_data_loaded:
            return
        with self._load_lock:
            if self._image_data_loaded:
                return
            hdu = self._hdul[self.hdu_index]
            data = hdu.data
            if data is None:
                raise HTTPException(status_code=400, detail=f"No image data found in segmentation FITS {self.fits_file_path}.")
            if getattr(data, "ndim", 0) > 2:
                data = data[0, ...]
            data = np.nan_to_num(data, nan=0.0, posinf=0.0, neginf=0.0)
            if not np.issubdtype(data.dtype, np.integer):
                data = np.rint(data).astype(np.int32)
            else:
                data = data.astype(np.int32, copy=False)
            if self.flip_required and not self._flip_applied:
                try:
                    data = np.flipud(data)
                    self._flip_applied = True
                except Exception as exc:
                    print(f"[segments] Failed to flip data for {self.fits_file_path}: {exc}")
            self.image_data = data
            self.height, self.width = data.shape[-2:]
            self.max_level = max(0, int(np.ceil(np.log2(max(self.width, self.height) / self.tile_size))))
            self._image_data_loaded = True
            self._label_min = None
            self._label_max = None

    def _ensure_label_bounds(self):
        if self._label_min is not None and self._label_max is not None:
            return
        self._ensure_image_data_loaded()
        data = self.image_data
        if data is None or data.size == 0:
            self._label_min, self._label_max = 0, 1
            return
        min_val = int(np.min(data))
        max_val = int(np.max(data))
        if min_val == max_val:
            max_val = min_val + 1
        self._label_min = min_val
        self._label_max = max_val

    def _normalized_label(self, label: int) -> float:
        self._ensure_label_bounds()
        min_val = self._label_min or 0
        max_val = self._label_max or 1
        span = max(max_val - min_val, 1)
        return max(0.0, min(1.0, (int(label) - min_val) / span))

    def _color_for_fraction(self, fraction: float):
        func = COLOR_MAPS_PY.get(self.color_map)
        if not callable(func):
            return (255, 255, 255, 180)
        idx = int(max(0.0, min(1.0, fraction)) * 255)
        r, g, b = func(idx)
        return (int(r), int(g), int(b), 180)

    def set_color_map(self, color_map_name: str):
        requested = (color_map_name or SEGMENT_DEFAULT_COLOR_MAP).strip()
        name = resolve_color_map_key(requested)
        if not name:
            if requested and requested.lower() != SEGMENT_DEFAULT_COLOR_MAP:
                print(f"[segments] Unknown color map '{color_map_name}', falling back to '{SEGMENT_DEFAULT_COLOR_MAP}'")
            name = SEGMENT_DEFAULT_COLOR_MAP
        if getattr(self, "color_map", None) == name:
            return
        self.color_map = name
        self._palette.clear()

    def _color_for_label(self, label: int):
        if label == 0:
            return (0, 0, 0, 0)
        if self.color_map != SEGMENT_DEFAULT_COLOR_MAP:
            return self._color_for_fraction(self._normalized_label(label))
        cached = self._palette.get(label)
        if cached:
            return cached
        digest = hashlib.sha1(str(label).encode('utf-8')).digest()
        r = 60 + digest[0] % 180
        g = 60 + digest[1] % 180
        b = 60 + digest[2] % 180
        color = (r, g, b, 170)
        self._palette[label] = color
        return color

    def _rgba_hex(self, rgba):
        return "#{:02X}{:02X}{:02X}".format(rgba[0], rgba[1], rgba[2])

    def get_palette_preview(self, limit: int = 12):
        self._ensure_image_data_loaded()
        preview = []
        if self.color_map == SEGMENT_DEFAULT_COLOR_MAP:
            flat = self.image_data.ravel()
            stride = max(1, flat.size // 200000)
            sample = flat[::stride]
            unique_vals = np.unique(sample)
            for raw_val in unique_vals:
                label = int(raw_val)
                if label == 0:
                    continue
                color = self._color_for_label(label)
                preview.append({
                    "label": label,
                    "color": self._rgba_hex(color),
                    "alpha": round(color[3] / 255.0, 2)
                })
                if len(preview) >= limit:
                    break
        else:
            steps = min(limit, 12)
            for idx in range(steps):
                fraction = idx / max(steps - 1, 1)
                color = self._color_for_fraction(fraction)
                preview.append({
                    "label": round(fraction, 2),
                    "color": self._rgba_hex(color),
                    "alpha": round(color[3] / 255.0, 2)
                })
        return preview

    def get_tile_info(self):
        self._ensure_image_data_loaded()
        return {
            "width": self.width,
            "height": self.height,
            "tileSize": self.tile_size,
            "maxLevel": self.max_level,
            "color_map": self.color_map
        }

    def _extract_region(self, level, x, y):
        self._ensure_image_data_loaded()
        scale = 2 ** (self.max_level - level)
        start_x = x * self.tile_size * scale
        start_y = y * self.tile_size * scale

        if scale <= 1:
            src_width = self.tile_size * scale
            src_height = self.tile_size * scale
            read_start_x = start_x
            read_start_y = start_y
            read_end_x = start_x + src_width
            read_end_y = start_y + src_height
            int_start_x = int(np.floor(max(0, read_start_x)))
            int_start_y = int(np.floor(max(0, read_start_y)))
            int_end_x = int(np.ceil(min(self.width, read_end_x)))
            int_end_y = int(np.ceil(min(self.height, read_end_y)))

            if int_start_x >= int_end_x or int_start_y >= int_end_y:
                return np.zeros((self.tile_size, self.tile_size), dtype=np.int32)

            region = self.image_data[int_start_y:int_end_y, int_start_x:int_end_x]
            if scale < 1:
                region = resize(
                    region,
                    (self.tile_size, self.tile_size),
                    order=0,
                    preserve_range=True,
                    anti_aliasing=False,
                    mode='edge'
                )
                return np.rint(region).astype(np.int32)

            if region.shape[0] != self.tile_size or region.shape[1] != self.tile_size:
                padded = np.zeros((self.tile_size, self.tile_size), dtype=region.dtype)
                padded[:region.shape[0], :region.shape[1]] = region
                return padded.astype(np.int32)
            return region.astype(np.int32, copy=False)

        region_start_x = start_x
        region_start_y = start_y
        region_end_x = min(region_start_x + self.tile_size * scale, self.width)
        region_end_y = min(region_start_y + self.tile_size * scale, self.height)
        stride = max(1, int(scale))
        y0, y1 = int(region_start_y), int(region_end_y)
        x0, x1 = int(region_start_x), int(region_end_x)
        sampled_region = self.image_data[y0:y1:stride, x0:x1:stride]
        if sampled_region.shape[0] < self.tile_size or sampled_region.shape[1] < self.tile_size:
            padded = np.zeros((self.tile_size, self.tile_size), dtype=sampled_region.dtype)
            padded[:sampled_region.shape[0], :sampled_region.shape[1]] = sampled_region
            return padded.astype(np.int32)
        return sampled_region.astype(np.int32, copy=False)

    def get_tile(self, level, x, y):
        try:
            tile_data = self._extract_region(level, x, y)
            tile_data = np.nan_to_num(tile_data, nan=0).astype(np.int32, copy=False)
            flat = tile_data.ravel()
            unique_vals, inverse = np.unique(flat, return_inverse=True)
            if unique_vals.size == 0:
                rgba = np.zeros((self.tile_size, self.tile_size, 4), dtype=np.uint8)
            else:
                colors = np.empty((unique_vals.size, 4), dtype=np.uint8)
                for idx, raw_val in enumerate(unique_vals):
                    colors[idx] = self._color_for_label(int(raw_val))
                rgba = colors[inverse].reshape(tile_data.shape[0], tile_data.shape[1], 4)
            img = Image.fromarray(rgba, 'RGBA')
            buffer = io.BytesIO()
            img.save(buffer, format='PNG', optimize=True, compress_level=3)
            return buffer.getvalue()
        except Exception as exc:
            print(f"[segments] Error generating tile ({level},{x},{y}) for {self.fits_file_path}: {exc}")
            return None

    def cleanup(self):
        if hasattr(self, '_hdul'):
            try:
                self._hdul.close()
            except Exception:
                pass
        self.image_data = None


ALIGNMENT_SCALE_RTOL = 5e-3
ALIGNMENT_SCALE_ATOL = 1e-6
ALIGNMENT_CENTER_TOL_ARCSEC = 1.0


def _get_base_header_and_shape(session_data):
    fits_file = session_data.get("current_fits_file")
    if not fits_file:
        return None, None, None, None
    hdu_index = int(session_data.get("current_hdu_index", 0))
    file_id = make_file_id(fits_file, hdu_index)
    session_generators = session_data.get("active_tile_generators") or {}
    base_gen = session_generators.get(file_id)
    if base_gen is not None:
        header = base_gen.header.copy() if hasattr(base_gen.header, "copy") else base_gen.header
        shape = (int(base_gen.height), int(base_gen.width))
        base_flip = getattr(base_gen, "flip_required", False)
        return header, shape, file_id, base_flip
    try:
        with fits.open(fits_file, memmap=True, lazy_load_hdus=True) as hdul:
            hdu = hdul[hdu_index]
            header = hdu.header.copy()
            data = hdu.data
            shape = None
            if data is not None and getattr(data, "ndim", 0) >= 2:
                dims = data.shape
                shape = (int(dims[-2]), int(dims[-1]))
            flip_y, _, _ = analyze_wcs_orientation(header, None)
            return header, shape, file_id, bool(flip_y)
    except Exception as exc:
        logger.warning("Failed to load base FITS header for alignment check: %s", exc)
    return None, None, file_id, None


def _compare_segment_alignment(base_header, base_shape, segment_header, segment_shape):
    summary = {
        "base_shape": list(base_shape) if base_shape else None,
        "segment_shape": list(segment_shape) if segment_shape else None
    }
    needs = False
    reasons = []
    if base_shape and segment_shape and tuple(base_shape) != tuple(segment_shape):
        needs = True
        reasons.append(f"Pixel dimensions differ (segment: {segment_shape}, base: {base_shape})")
    try:
        base_wcs = WCS(base_header).celestial
        seg_wcs = WCS(segment_header).celestial
        base_scales = proj_plane_pixel_scales(base_wcs)
        seg_scales = proj_plane_pixel_scales(seg_wcs)
        summary["base_scale_arcsec"] = [float(s * 3600.0) for s in base_scales[:2]]
        summary["segment_scale_arcsec"] = [float(s * 3600.0) for s in seg_scales[:2]]
        if not np.allclose(base_scales[:2], seg_scales[:2], rtol=ALIGNMENT_SCALE_RTOL, atol=ALIGNMENT_SCALE_ATOL):
            needs = True
            reasons.append("Pixel scale differs between base image and segment map")
        if base_shape and segment_shape:
            base_center = base_wcs.pixel_to_world(base_shape[1] / 2.0, base_shape[0] / 2.0)
            seg_center = seg_wcs.pixel_to_world(segment_shape[1] / 2.0, segment_shape[0] / 2.0)
            if hasattr(base_center, "separation"):
                offset = float(base_center.separation(seg_center).arcsecond)
                summary["center_offset_arcsec"] = offset
                if offset > ALIGNMENT_CENTER_TOL_ARCSEC:
                    needs = True
                    reasons.append(f"Pointing differs by {offset:.2f} arcsec")
    except Exception as exc:
        summary["comparison_error"] = str(exc)
        needs = True
        reasons.append("Unable to compare WCS metadata between images")
    summary["needs_reprojection"] = needs
    summary["reasons"] = reasons
    return needs, reasons, summary


def _reproject_segment_to_base(generator: SegmentTileGenerator, target_header, target_shape):
    generator._ensure_image_data_loaded()
    source_wcs = WCS(generator.header)
    target_wcs = WCS(target_header)
    data = generator.image_data.astype(np.float32, copy=False)
    if getattr(generator, "_flip_applied", False):
        data = np.flipud(data)
    reprojected, _ = reproject_interp(
        (data, source_wcs),
        target_wcs,
        shape_out=target_shape,
        order=0
    )
    reprojected = np.nan_to_num(reprojected, nan=0.0)
    generator.image_data = np.rint(reprojected).astype(np.int32)
    generator.height, generator.width = target_shape
    generator.max_level = max(0, int(np.ceil(np.log2(max(generator.width, generator.height) / generator.tile_size))))
    generator.header = target_header.copy() if hasattr(target_header, "copy") else copy.deepcopy(target_header)
    generator._image_data_loaded = True
    generator._label_min = None
    generator._label_max = None
    flip_y, _, flipped = analyze_wcs_orientation(generator.header, generator.image_data)
    if flipped is not None:
        generator.image_data = np.asarray(flipped, dtype=np.int32)
    generator.flip_required = bool(flip_y)
    generator._flip_applied = bool(flip_y)


def _resolve_segment_path(segment_name: str) -> Path:
    if not segment_name or not segment_name.strip():
        raise HTTPException(status_code=400, detail="segment_name is required")
    normalized = segment_name.strip().strip("/\\")
    allowed_roots = [
        SEGMENTS_DIRECTORY,
        FILES_ROOT
    ]

    def _within_allowed(path: Path) -> bool:
        path_str = str(path)
        for root in allowed_roots:
            if path_str.startswith(str(root)):
                return True
        return False

    candidates = []

    def _add_candidate(base: Path, rel: str):
        try:
            candidates.append((base / rel).resolve())
        except Exception:
            pass

    candidates.append((SEGMENTS_DIRECTORY / normalized).resolve())
    candidates.append((FILES_ROOT / normalized).resolve())

    lowered = normalized.lower()
    if lowered.startswith('files/'):
        trimmed = normalized.split('/', 1)[1]
        _add_candidate(FILES_ROOT, trimmed)
        _add_candidate(SEGMENTS_DIRECTORY, trimmed)
    if lowered.startswith('segments/'):
        trimmed = normalized.split('/', 1)[1]
        _add_candidate(SEGMENTS_DIRECTORY, trimmed)

    as_path = Path(segment_name)
    if as_path.is_absolute():
        try:
            candidates.append(as_path.resolve())
        except Exception:
            pass

    seen = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if candidate.exists() and _within_allowed(candidate):
            return candidate

    raise HTTPException(status_code=404, detail=f"Segment file not found or not allowed: {segment_name}")


async def _get_or_create_segment_generator(session_data, segment_name: str, segment_path: Path, color_map: str | None = None, base_file_id: str | None = None):
    segment_generators = session_data.setdefault("segment_generators", {})
    for seg_id, entry in segment_generators.items():
        if entry.get("name") == segment_name and entry.get("base_id") == base_file_id:
            generator = entry.get("generator")
            if color_map:
                try:
                    generator.set_color_map(color_map)
                except Exception as exc:
                    print(f"[segments] Failed to set color map '{color_map}': {exc}")
            return seg_id, generator
    loop = asyncio.get_running_loop()
    generator = await loop.run_in_executor(
        app.state.thread_executor,
        functools.partial(SegmentTileGenerator, str(segment_path))
    )
    segment_id = secrets.token_urlsafe(12)
    if color_map:
        try:
            generator.set_color_map(color_map)
        except Exception as exc:
            print(f"[segments] Failed to set color map '{color_map}' on new generator: {exc}")
    segment_generators[segment_id] = {
        "name": segment_name,
        "base_id": base_file_id,
        "generator": generator
    }
    return segment_id, generator


def _get_segment_generator_by_id(session_data, segment_id: str):
    generators = session_data.get("segment_generators") or {}
    entry = generators.get(segment_id)
    if not entry:
        return None, None
    return entry.get("generator"), entry.get("name")
@app.get("/fits-histogram/")
async def get_fits_histogram(
    request: Request,
    bins: int = Query(FITS_HISTOGRAM_DEFAULT_BINS),
    min_val: float = Query(None),
    max_val: float = Query(None),
    filepath: str | None = Query(None, description="Optional FITS path; does not change the active image"),
    hdu: int | None = Query(None, description="Optional HDU for filepath")
):
    """Generate histogram data for the current FITS file (session-aware, robust sampling, no all-zero bins)."""
    try:
        # Prefer session-scoped state; fallback to global
        session = getattr(request.state, "session", None)
        session_data = session.data if session is not None else None

        explicit_file = bool(filepath and str(filepath).strip())
        if explicit_file:
            current_file = str(_resolve_browser_fits_path(str(filepath)))
            hdu_index = int(hdu if hdu is not None else 0)
        elif session_data is not None:
            current_file = session_data.get("current_fits_file")
            hdu_index = int(session_data.get("current_hdu_index", DEFAULT_HDU_INDEX))
        else:
            current_file = getattr(app.state, "current_fits_file", None)
            hdu_index = getattr(app.state, "current_hdu_index", DEFAULT_HDU_INDEX)

        if not current_file:
            return JSONResponse(status_code=400, content={"error": "No FITS file currently loaded"})

        # Try to use the session tile generator data (matches displayed image and orientation)
        image_data_raw = None
        height = width = None
        if session_data is not None and not explicit_file:
            file_id = make_file_id(current_file, hdu_index)
            session_generators = session_data.setdefault("active_tile_generators", {})
            gen = session_generators.get(file_id)
            if gen is not None:
                # Reuse the tile generator's single in-RAM load instead of opening a
                # second memmap and re-reading the whole file. On slow Colab Drive/FUSE
                # storage this avoids a duplicate full-file read that competes with the
                # tile load for bandwidth and roughly doubles first-load time.
                if getattr(gen, "image_data", None) is None:
                    try:
                        loop = asyncio.get_running_loop()
                        await loop.run_in_executor(app.state.thread_executor, gen._ensure_image_data_loaded)
                    except Exception:
                        pass
                if getattr(gen, "image_data", None) is not None:
                    image_data_raw = gen.image_data
                    height, width = image_data_raw.shape[-2:]

        # Fallback: open file if no generator data present
        if image_data_raw is None:
            full_path = Path(current_file)
            if not full_path.exists() and not str(full_path).startswith(str(FILES_DIRECTORY)):
                full_path = Path(FILES_DIRECTORY) / current_file
            if not full_path.exists():
                return JSONResponse(status_code=404, content={"error": f"FITS file not found: {full_path}"})

            with fits.open(full_path, memmap=True, lazy_load_hdus=True) as hdul:
                if hdu_index < 0 or hdu_index >= len(hdul):
                    return JSONResponse(
                        status_code=400,
                        content={"error": f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs."}
                    )
                hdu = hdul[hdu_index]
                if hdu.data is None or hdu.data.ndim < 2:
                    return JSONResponse(status_code=400, content={"error": "Selected HDU has no 2D image data."})
                image_data_raw = hdu.data
                if image_data_raw.ndim > 2:
                    if image_data_raw.ndim == 3:
                        image_data_raw = image_data_raw[0, :, :]
                    elif image_data_raw.ndim == 4:
                        image_data_raw = image_data_raw[0, 0, :, :]
                    else:
                        return JSONResponse(
                            status_code=400,
                            content={"error": f"Image data has {image_data_raw.ndim} dimensions; histogram supports 2D/3D/4D (first slice)."}
                        )
                height, width = image_data_raw.shape[-2:]

        # Robust sampling: keep at most MAX_POINTS_FOR_FULL_HISTOGRAM points
        total_points = int(image_data_raw.size)
        if total_points > MAX_POINTS_FOR_FULL_HISTOGRAM:
            ratio = total_points / MAX_POINTS_FOR_FULL_HISTOGRAM
            stride = max(1, int(np.sqrt(ratio)))
            sampled = image_data_raw[::stride, ::stride]
            finite_vals = sampled[np.isfinite(sampled)] if sampled.size > 0 else np.array([])
            sampled_flag = True
            print(f"Histogram: Strided sampling (stride={stride}) on {image_data_raw.shape}, ~{finite_vals.size} finite points.")
        else:
            finite_vals = image_data_raw[np.isfinite(image_data_raw)]
            sampled_flag = False
            print(f"Histogram: Using all {finite_vals.size} finite points.")

        if finite_vals.size == 0:
            # Respect provided range if any, else default
            hist_range_min = min_val if min_val is not None else 0.0
            hist_range_max = max_val if max_val is not None else 1.0
            if hist_range_min >= hist_range_max:
                hist_range_max = hist_range_min + 1e-6
            counts, bin_edges = np.histogram([], bins=bins, range=(hist_range_min, hist_range_max))
            return JSONResponse(content={
                "counts": counts.tolist(),
                "bin_edges": bin_edges.tolist(),
                "min_value": hist_range_min,
                "max_value": hist_range_max,
                "data_overall_min": hist_range_min,
                "data_overall_max": hist_range_max,
                "width": width or 0,
                "height": height or 0,
                "sampled": sampled_flag,
                "query_min_val": min_val,
                "query_max_val": max_val,
                "notes": "No finite data found; used specified/default range."
            })

        # Overall finite data range
        actual_data_min = float(np.min(finite_vals))
        actual_data_max = float(np.max(finite_vals))
        if actual_data_min >= actual_data_max:
            actual_data_max = actual_data_min + 1e-6

        # Use user range if valid; else data-derived range
        if min_val is None or max_val is None or min_val >= max_val:
            current_min_val_hist = actual_data_min
            current_max_val_hist = actual_data_max
            range_notes = "Used data range."
        else:
            current_min_val_hist = float(min_val)
            current_max_val_hist = float(max_val)
            if current_min_val_hist >= current_max_val_hist:
                current_max_val_hist = current_min_val_hist + 1e-6
            range_notes = "Used user-specified range."

        counts, bin_edges_out = np.histogram(
            finite_vals, bins=bins, range=(current_min_val_hist, current_max_val_hist)
        )

        # Avoid all-zero bins by falling back to auto-range once
        if counts.sum() == 0 and finite_vals.size > 0:
            counts, bin_edges_out = np.histogram(
                finite_vals, bins=bins, range=(actual_data_min, actual_data_max)
            )
            current_min_val_hist = actual_data_min
            current_max_val_hist = actual_data_max
            range_notes = "User range produced no hits; fell back to data range."

        return JSONResponse(content={
            "counts": counts.tolist(),
            "bin_edges": bin_edges_out.tolist(),
            "min_value": float(current_min_val_hist),
            "max_value": float(current_max_val_hist),
            "data_overall_min": actual_data_min,
            "data_overall_max": actual_data_max,
            "width": width,
            "height": height,
            "sampled": sampled_flag,
            "notes": range_notes,
            "query_min_val": min_val,
            "query_max_val": max_val
        })

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error generating histogram: {e}")
        import traceback
        print(traceback.format_exc())
        return JSONResponse(status_code=500, content={"error": f"Failed to generate histogram: {str(e)}"})
@app.get("/fits-header/{filepath:path}")
async def get_fits_header(filepath: str, hdu_index: int = Query(0, description="Index of the HDU to read the header from")):
    """Retrieve the header of a specific HDU from a FITS file."""
    def _parse_fast_header_card(card: str):
        key = card[:8].strip()
        if not key or key == "END" or card[8:10] != "= ":
            return None

        raw = card[10:].rstrip()
        in_quote = False
        slash_index = None
        for idx, ch in enumerate(raw):
            if ch == "'":
                in_quote = not in_quote
            elif ch == "/" and not in_quote:
                slash_index = idx
                break

        value_text = raw[:slash_index].strip() if slash_index is not None else raw.strip()
        comment = raw[slash_index + 1:].strip() if slash_index is not None else ""

        if value_text.startswith("'"):
            end = value_text.rfind("'")
            value = value_text[1:end].strip() if end > 0 else value_text.strip("'").strip()
        elif value_text in {"T", "F"}:
            value = value_text == "T"
        else:
            try:
                value = int(value_text)
            except Exception:
                try:
                    value = float(value_text.replace("D", "E"))
                except Exception:
                    value = value_text
        return key, value, comment

    def _skip_fast_fits_data(fh, header: dict) -> None:
        block_size = 2880
        try:
            bitpix = abs(int(header.get("BITPIX", 0) or 0))
            byte_per_value = bitpix // 8
            naxis = int(header.get("NAXIS", 0) or 0)
            values = 1
            for axis in range(1, naxis + 1):
                values *= int(header.get(f"NAXIS{axis}", 0) or 0)
            pcount = int(header.get("PCOUNT", 0) or 0)
            gcount = int(header.get("GCOUNT", 1) or 1)
            data_bytes = int(gcount * (pcount + values * byte_per_value)) if naxis > 0 else int(pcount)
            padded = ((data_bytes + block_size - 1) // block_size) * block_size
            if padded:
                fh.seek(padded, os.SEEK_CUR)
        except Exception:
            pass

    def _fast_header_from_fits(path: Path, target_hdu: int):
        block_size = 2880
        with open(path, "rb") as fh:
            index = 0
            while True:
                header = {}
                header_list = []
                found_end = False

                while True:
                    block = fh.read(block_size)
                    if not block or len(block) < block_size:
                        raise HTTPException(status_code=400, detail=f"Invalid HDU index: {target_hdu}. File has {index} HDUs.")
                    for pos in range(0, block_size, 80):
                        card = block[pos:pos + 80].decode("ascii", errors="replace")
                        key = card[:8].strip()
                        if key == "END":
                            found_end = True
                            break
                        parsed = _parse_fast_header_card(card)
                        if parsed is None:
                            continue
                        k, v, c = parsed
                        header[k] = v
                        header_list.append({"key": k, "value": repr(v), "comment": c})
                    if found_end:
                        break

                if index == target_hdu:
                    return header_list

                _skip_fast_fits_data(fh, header)
                index += 1

    try:
        # Construct the full path relative to the workspace or use absolute path
        # This assumes 'files/' directory or allows absolute paths
        if not os.path.isabs(filepath):
             # Adjust base path if files are not in the root
             base_path = Path(FILES_DIRECTORY) # Or Path(os.getcwd()) if files are elsewhere
             full_path = base_path / filepath
        else:
             full_path = Path(filepath)

        if not full_path.exists():
            raise HTTPException(status_code=404, detail=f"FITS file not found at: {full_path}")

        if _is_colab_drive_path(full_path):
            header_list = _fast_header_from_fits(full_path, int(hdu_index))
            return JSONResponse(content={"header": header_list, "hdu_index": hdu_index, "filename": full_path.name, "fast": True})

        with fits.open(full_path, memmap=True, lazy_load_hdus=True, do_not_scale_image_data=True) as hdul:
            if hdu_index < 0 or hdu_index >= len(hdul):
                 raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")

            header = hdul[hdu_index].header
            # Convert header to a list of key-value pairs for easier frontend handling
            header_list = [{"key": k, "value": repr(v), "comment": header.comments[k]} for k, v in header.items() if k] # Ensure key is not empty

            return JSONResponse(content={"header": header_list, "hdu_index": hdu_index, "filename": full_path.name})

    except FileNotFoundError:
         raise HTTPException(status_code=404, detail=f"FITS file not found at specified path: {filepath}")
    except HTTPException as http_exc:
        # Re-raise HTTP exceptions
        raise http_exc
    except Exception as e:
        # Log the error for debugging
        print(f"Error reading FITS header for {filepath}, HDU {hdu_index}: {e}")
        # Optionally, include traceback:
        # import traceback
        # print(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Failed to read FITS header: {str(e)}")

@app.get("/fits-hdu-info/{filepath:path}")
async def get_fits_hdu_info(filepath: str):
    """
    Returns a list of HDUs and their basic information for a given FITS file.
    """
    if ".." in filepath:
        raise HTTPException(status_code=400, detail="Invalid file path.")

    # The filepath from the frontend might not be prefixed with "files/", so we handle both cases.
    full_path = Path(filepath)
    if not full_path.exists():
        if not filepath.startswith(FILES_DIRECTORY):
            full_path = Path(FILES_DIRECTORY) / filepath

    if not full_path.exists():
        raise HTTPException(status_code=404, detail=f"FITS file not found at: {filepath}")

    def _image_shape_from_header(header):
        try:
            naxis = int(header.get("NAXIS", 0) or 0)
            if naxis <= 0:
                return None
            dims = []
            for axis in range(naxis, 0, -1):
                value = int(header.get(f"NAXIS{axis}", 0) or 0)
                if value <= 0:
                    return None
                dims.append(value)
            return tuple(dims)
        except Exception:
            return None

    def _dtype_from_header(header):
        bitpix = int(header.get("BITPIX", 0) or 0)
        if bitpix == 8:
            return "uint8"
        if bitpix == 16:
            return "int16"
        if bitpix == 32:
            return "int32"
        if bitpix == 64:
            return "int64"
        if bitpix == -32:
            return "float32"
        if bitpix == -64:
            return "float64"
        return "Unknown"

    def _parse_fast_card_value(raw: str):
        value = raw
        in_quote = False
        cut = len(value)
        for idx, ch in enumerate(value):
            if ch == "'":
                in_quote = not in_quote
            elif ch == "/" and not in_quote:
                cut = idx
                break
        value = value[:cut].strip()
        if not value:
            return None
        if value.startswith("'"):
            end = value.rfind("'")
            return value[1:end].strip() if end > 0 else value.strip("'").strip()
        if value in {"T", "F"}:
            return value == "T"
        try:
            return int(value)
        except Exception:
            pass
        try:
            return float(value.replace("D", "E"))
        except Exception:
            return value

    def _fast_hdu_info_from_fits_headers(path: Path):
        hdu_list = []
        recommended_index = -1
        max_pixels = 0
        block_size = 2880

        def _data_bytes_from_header(header: dict) -> int:
            try:
                bitpix = abs(int(header.get("BITPIX", 0) or 0))
                byte_per_value = bitpix // 8
                naxis = int(header.get("NAXIS", 0) or 0)
                values = 1
                for axis in range(1, naxis + 1):
                    values *= int(header.get(f"NAXIS{axis}", 0) or 0)
                pcount = int(header.get("PCOUNT", 0) or 0)
                gcount = int(header.get("GCOUNT", 1) or 1)
                return int(gcount * (pcount + values * byte_per_value)) if naxis > 0 else int(pcount)
            except Exception:
                return 0

        with open(path, "rb") as fh:
            index = 0
            while True:
                header = {}
                found_end = False

                while True:
                    block = fh.read(block_size)
                    if not block:
                        found_end = False
                        break
                    if len(block) < block_size:
                        found_end = False
                        break

                    for pos in range(0, block_size, 80):
                        card = block[pos:pos + 80].decode("ascii", errors="replace")
                        key = card[:8].strip()
                        if key == "END":
                            found_end = True
                            break
                        if key and card[8:10] == "= ":
                            header[key] = _parse_fast_card_value(card[10:])
                    if found_end:
                        break

                if not found_end:
                    break

                xtension = str(header.get("XTENSION", "") or "").strip().upper()
                is_primary = index == 0 and not xtension
                is_table = "TABLE" in xtension
                shape = _image_shape_from_header(header)
                is_image = (not is_table) and bool(shape)
                if is_image and shape and len(shape) >= 2:
                    num_pixels = int(np.prod(shape))
                    if num_pixels > max_pixels:
                        max_pixels = num_pixels
                        recommended_index = index

                info = {
                    "index": index,
                    "name": header.get("EXTNAME") or ("PRIMARY" if is_primary else f"HDU {index}"),
                    "type": "Primary" if is_primary else ("Table" if is_table else "Image"),
                    "isRecommended": False,
                }
                if is_image and shape:
                    info["dimensions"] = shape
                    info["dataType"] = _dtype_from_header(header)
                    info["bunit"] = header.get("BUNIT", "Unknown")
                    info["hasWCS"] = bool(header.get("CTYPE1") and header.get("CTYPE2"))
                elif is_table:
                    info["rows"] = int(header.get("NAXIS2", 0) or 0)
                    info["columns"] = int(header.get("TFIELDS", 0) or 0)
                hdu_list.append(info)

                data_bytes = _data_bytes_from_header(header)

                try:
                    padded = ((data_bytes + block_size - 1) // block_size) * block_size
                    if padded:
                        fh.seek(padded, os.SEEK_CUR)
                except Exception:
                    break
                index += 1

        for info in hdu_list:
            info["isRecommended"] = info["index"] == recommended_index
        return hdu_list

    try:
        # Header cards only. Building an Astropy WCS for every extension made
        # a few-hundred-HDU file wait several seconds before any name appeared.
        loop = asyncio.get_running_loop()
        executor = getattr(app.state, "thread_executor", None)
        hdu_list = await loop.run_in_executor(executor, _fast_hdu_info_from_fits_headers, full_path)
        try:
            file_size = full_path.stat().st_size
        except Exception:
            file_size = 0
        return JSONResponse(content={
            "hduList": hdu_list,
            "filename": full_path.name,
            "fast": True,
            "partial": False,
            "file_size": int(file_size),
        })
    except Exception as e:
        logger.error(f"Failed to read HDU info for {full_path}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to read HDU info: {str(e)}")


# Helper functions for image processing
import numpy

def linear(inputArray, scale_min=None, scale_max=None):
    """Performs linear scaling of the input numpy array."""
    imageData = numpy.array(inputArray, copy=True)

    if scale_min is None:
        scale_min = imageData.min()
    if scale_max is None:
        scale_max = imageData.max()

    imageData = imageData.clip(min=scale_min, max=scale_max)
    imageData = (imageData - scale_min) / (scale_max - scale_min)
    
    # Ensure data is within the 0.0 to 1.0 range
    imageData[imageData < 0] = 0.0
    imageData[imageData > 1] = 1.0
    
    return imageData


def build_sed_norm(mode: str, vmax_percentile: float, data: np.ndarray):
    """Return a matplotlib norm or None based on mode for SED (cutout) images.
    - mode 'power': PowerNorm with gamma SED_SQRT_NORM_GAMMA
    - mode 'log': LogNorm with vmin>0
    - mode 'linear': None (use vmin/vmax only)
    """
    try:
        vmax = np.percentile(data, vmax_percentile)
        if mode == 'power':
            print('doing power')
            return PowerNorm(gamma=SED_SQRT_NORM_GAMMA, vmin=0, vmax=vmax)
        if mode == 'log':
            # Ensure vmin>0 for log
            print('doing log')
            vmin = max(np.nanmin(data[data>0]) if np.any(data>0) else 1e-6, 1e-6)
            return LogNorm(vmin=vmin, vmax=max(vmax, vmin*10))
        # linear
        print('doing linear')
        return None
    except Exception as e:
        print(f"Error building SED norm: {e}")
        return None


def resolve_sed_norm_mode_for_filter(filter_name: str, default_group: str | None = None) -> str:
    """Resolve the effective normalization mode for a filter.
    Precedence:
      1) SED_NORM_MODE_BY_FILTER (exact filter override)
      2) SED_NORM_MODE_BY_GROUP (instrument group override)
      3) SED_NORM_MODE (global fallback)
    """
    try:
        key = (filter_name or '').upper()
        if key in SED_NORM_MODE_BY_FILTER:
            return SED_NORM_MODE_BY_FILTER[key]
        if default_group and default_group in SED_NORM_MODE_BY_GROUP:
            return SED_NORM_MODE_BY_GROUP[default_group]
        return SED_NORM_MODE
    except Exception:
        return SED_NORM_MODE


def freeze_sed_inset_axes_for_save(fig, main_ax):
    """Resolve axes_grid1 inset locators before savefig so bad inset geometry cannot crash SED output."""
    try:
        renderer = fig.canvas.get_renderer()
    except Exception:
        try:
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
        except Exception as e:
            print(f"[SED] Could not prepare renderer for inset validation: {e}")
            return

    for child_ax in list(fig.axes):
        if child_ax is main_ax:
            continue
        try:
            locator = child_ax.get_axes_locator()
            bbox = locator(child_ax, renderer) if locator is not None else child_ax.get_position()
            bounds = tuple(float(v) for v in bbox.bounds)
            if (
                len(bounds) == 4
                and all(np.isfinite(bounds))
                and bounds[2] > 0
                and bounds[3] > 0
            ):
                child_ax.set_axes_locator(None)
                child_ax.set_position(bbox)
            else:
                print(f"[SED] Removing inset with invalid bbox before save: {bounds}")
                child_ax.remove()
        except Exception as e:
            print(f"[SED] Removing inset that failed bbox validation before save: {e}")
            try:
                child_ax.remove()
            except Exception:
                pass


@app.get("/generate-sed/")
async def generate_sed_optimized(
    request: Request,
    ra: float,
    dec: float,
    catalog_name: str,
    galaxy_name: str = None,
    ra_col: Optional[str] = Query(None, description="Override RA column name for SED"),
    dec_col: Optional[str] = Query(None, description="Override DEC column name for SED")
):
    """SED plot generation that accepts catalog_name, derives galaxy from row (ignores JS galaxy_name),
    searches recursively under FILES_DIRECTORY with galaxy-token preference, and keeps cutouts/RGB logic."""
    print('given galaxy_name',galaxy_name)
    try:
        if np.isnan(ra) or np.isinf(ra) or np.isnan(dec) or np.isinf(dec):
            return JSONResponse(status_code=400, content={"error": "Invalid RA/Dec coordinates"})

        # RA can be represented as e.g. 184.7172 or -175.2828 (same direction modulo 360).
        # Normalize by adding 360 when RA is negative, then wrap to [0, 360).
        try:
            ra = float(ra)
            if ra < 0:
                ra = ra + 360.0
            ra = ra % 360.0
        except Exception:
            pass

        print(f"[[DEBUG]] generate_sed_optimized CALLED. ra: {ra} dec: {dec} catalog_name: {catalog_name} (ignoring JS galaxy_name)")

        # 1) Load catalog (support catalogs/, files/, files/uploads/)
        catalog_table = loaded_catalogs.get(catalog_name)
        if catalog_table is None:
            print(f"SED: Loading catalog '{catalog_name}'...")
            base_dir = Path(".").resolve()
            candidates = [
                (base_dir, base_dir / catalog_name),
                (base_dir / CATALOGS_DIRECTORY, base_dir / CATALOGS_DIRECTORY / catalog_name),
                (base_dir / UPLOADS_DIRECTORY, base_dir / UPLOADS_DIRECTORY / catalog_name),
                (base_dir / FILES_DIRECTORY, base_dir / FILES_DIRECTORY / catalog_name),
            ]
            found_dir = None
            for parent_dir, fullp in candidates:
                try:
                    if fullp.is_file():
                        found_dir = parent_dir
                        break
                except Exception:
                    continue
            # Fallback to catalogs_dir if not found by probing
            probe_dir = found_dir if found_dir is not None else catalogs_dir
            catalog_table = get_astropy_table_from_catalog(catalog_name, Path(probe_dir))
            if catalog_table is None:
                return JSONResponse(status_code=404, content={"error": f"Failed to load catalog '{catalog_name}'"})
            loaded_catalogs[catalog_name] = catalog_table

        # 2) Find nearest row
        available_cols_lower = {c.lower(): c for c in catalog_table.colnames}
        # Prefer explicit overrides if valid
        ra_col_name = available_cols_lower.get((ra_col or '').lower()) if ra_col else None
        dec_col_name = available_cols_lower.get((dec_col or '').lower()) if dec_col else None
        # Fallback to candidate lists (case-insensitive)
        if not ra_col_name:
            ra_col_name = next((available_cols_lower[name.lower()] for name in RA_COLUMN_NAMES if name.lower() in available_cols_lower), None)
        if not dec_col_name:
            dec_col_name = next((available_cols_lower[name.lower()] for name in DEC_COLUMN_NAMES if name.lower() in available_cols_lower), None)
        # Final PHANGS fallback
        if not ra_col_name:
            ra_col_name = available_cols_lower.get('phangs_ra')
        if not dec_col_name:
            dec_col_name = available_cols_lower.get('phangs_dec')
        if not ra_col_name or not dec_col_name:
            return JSONResponse(status_code=400, content={"error": "Could not find RA and DEC columns in catalog"})

        # Robust RA/DEC normalization to degrees. Do not infer radians from
        # magnitude alone: valid degree coordinates (especially declinations)
        # commonly fall inside [-2*pi, 2*pi].
        def _parse_sexagesimal(s: str, is_ra: bool) -> float:
            try:
                import re
                txt = str(s).strip().lower()
                nums = re.findall(r'[+-]?\d+(?:\.\d+)?', txt)
                if not nums:
                    return float('nan')
                a0 = float(nums[0])
                a1 = float(nums[1]) if len(nums) > 1 else 0.0
                a2 = float(nums[2]) if len(nums) > 2 else 0.0
                sign = -1.0 if a0 < 0 else 1.0
                a0 = abs(a0)
                val = a0 + a1/60.0 + a2/3600.0
                if is_ra:
                    return sign * val * 15.0
                return sign * val
            except Exception:
                return float('nan')

        def _normalize_coord_value(val, is_ra: bool, col_name: str | None = None) -> float:
            try:
                # Astropy Quantity with angle units
                try:
                    from astropy import units as u
                    if hasattr(val, 'unit') and getattr(val, 'unit') is not None:
                        q = val
                        try:
                            return float(q.to(u.deg).value)
                        except Exception:
                            try:
                                return float((q.to(u.hourangle)).to(u.deg).value)
                            except Exception:
                                pass
                except Exception:
                    pass

                name = (col_name or '').lower()

                # Plain numeric strings are degrees unless the column explicitly
                # identifies hours/radians. Formatted values remain sexagesimal.
                if isinstance(val, str):
                    txt = val.strip()
                    try:
                        val = float(txt)
                    except Exception:
                        out = _parse_sexagesimal(txt, is_ra)
                        if np.isfinite(out):
                            return out
                        return float('nan')

                # numpy scalar -> python
                if hasattr(val, 'item'):
                    val = val.item()

                if isinstance(val, (int, float, np.number)):
                    v = float(val)
                    if not np.isfinite(v):
                        return float('nan')
                    # Convert only when the column explicitly declares radians.
                    if ('rad' in name) and ('radius' not in name):
                        return v * (180.0/np.pi)
                    # hours for RA
                    if is_ra and (('hms' in name) or ('hour' in name)):
                        return v * 15.0
                    return v
            except Exception:
                return float('nan')
            return float('nan')

        try:
            ra_col_data = catalog_table[ra_col_name]
            dec_col_data = catalog_table[dec_col_name]
            ra_vals_deg = np.array([_normalize_coord_value(v, True, ra_col_name) for v in ra_col_data], dtype=float)
            dec_vals_deg = np.array([_normalize_coord_value(v, False, dec_col_name) for v in dec_col_data], dtype=float)
        except Exception as e_norm:
            return JSONResponse(status_code=500, content={"error": f"Error processing RA/DEC columns: {str(e_norm)}"})

        # Wrap catalog RAs too so -175 and 185 compare correctly.
        try:
            ra_vals_deg = np.where(np.isfinite(ra_vals_deg), np.mod(ra_vals_deg, 360.0), ra_vals_deg)
        except Exception:
            pass

        # Compute angular separation on the sphere (robust for wrap-around and near poles).
        try:
            catalog_coords = SkyCoord(ra=ra_vals_deg * u.deg, dec=dec_vals_deg * u.deg, frame='icrs')
            search_coord = SkyCoord(ra=ra * u.deg, dec=dec * u.deg, frame='icrs')
            separations = search_coord.separation(catalog_coords).deg
            closest_idx = int(np.nanargmin(separations))
            closest_sep_deg = float(separations[closest_idx])
        except Exception:
            # Fallback: planar approximation with RA wrap
            ra_diff = np.abs(ra_vals_deg - ra)
            ra_diff = np.where(ra_diff > 180.0, 360.0 - ra_diff, ra_diff)
            dec_diff = np.abs(dec_vals_deg - dec)
            distances = np.sqrt((ra_diff * np.cos(np.radians(dec)))**2 + dec_diff**2)
            closest_idx = int(np.nanargmin(distances))
            closest_sep_deg = float(distances[closest_idx])

        if closest_sep_deg > SED_COORDINATE_TOLERANCE:
            return JSONResponse(status_code=404, content={"error": "No object found near specified coordinates"})
        closest_obj = catalog_table[closest_idx]
        available_cols = set(catalog_table.colnames)
        available_cols_by_lower = {str(c).lower(): c for c in catalog_table.colnames}

        # 3) Derive galaxy from the matched row (ignore JS galaxy_name)
        def _first_non_empty_string(*vals):
            for v in vals:
                if isinstance(v, str):
                    s = v.strip()
                    if s:
                        return s
            return None

        galaxy_from_row = _first_non_empty_string(
            str(closest_obj.get(SED_COL_GALAXY, '') if SED_COL_GALAXY in available_cols else ''),
            str(closest_obj.get('galaxy', '')),
            str(closest_obj.get('galaxy_name', '')),
            str(closest_obj.get('gal_name', '')),
            str(closest_obj.get('PHANGS_GALAXY', '')),
            str(closest_obj.get('NAME', '')),
            str(closest_obj.get('name', ''))
        )
        target_galaxy_name = galaxy_from_row if galaxy_from_row else SED_DEFAULT_GALAXY_NAME
        print(f"[SED] Galaxy from row: {target_galaxy_name}")
        import re


            # Final fallback: try to parse galaxy name from the catalog_name filename if still unknown/invalid
        print('catalog name:', catalog_name)
        print('target_galaxy_name:', target_galaxy_name)
        try:
            if (target_galaxy_name=='UnknownGalaxy'):
                base_name = Path(str(catalog_name)).name.lower()
                print('base_name after pathlib:', base_name)
                
                # Enhanced pattern to match galaxy names with optional suffixes and delimiters (e.g., ngc628c, ngc0628, ic5332a)
                # Use lookarounds so underscores/dashes/spaces or end-of-string count as boundaries
                pattern = r"(?<![a-z0-9])(ngc|ic|m|ugc|eso|pgc|arp)\s*0*(\d+)[a-z]*?(?=[^a-z0-9]|$)"
                print('searching pattern:', pattern)
                print('in base_name:', base_name)
                
                m = re.search(pattern, base_name, re.IGNORECASE)
                print('match found:', m)
                
                if m:
                    print('match groups:', m.groups())
                    prefix, digits = m.group(1).lower(), m.group(2)
                    print('prefix:', prefix, 'digits:', digits)
                    
                    # Normalize the galaxy name format
                    if prefix in ['ngc', 'ic']:
                        candidate = f"{prefix.upper()}{digits.zfill(4)}"  # NGC0628, IC1623
                    elif prefix == 'm':
                        candidate = f"M{digits}"  # M31, M51
                    else:
                        candidate = f"{prefix.upper()}{digits}"  # UGC1234, ESO137
                    
                    target_galaxy_name = candidate
                    print(f"RGB Cutouts: Galaxy name parsed from catalog filename: {target_galaxy_name}")
                else:
                    print('No regex match found')
        except Exception as e:
            print('Exception in filename parsing:', e)
            pass

        # Tokens (ngc628/ngc0628/ngc628mosaic)
        import re
        def build_galaxy_tokens(name: str) -> list[str]:
            if not name:
                return []
            g = name.strip().lower()
            if not g or g in ("unknown", "unknowngalaxy"):
                return []
            base = re.sub(r'[\s_\-]+', '', g)
            tokens = {g, base}
            m = re.match(r'([a-z]+)\s*0*(\d+)', base)
            if m:
                prefix, digits = m.group(1), m.group(2)
                tokens.add(f"{prefix}{digits}")             # ngc628
                tokens.add(f"{prefix}{digits.zfill(4)}")    # ngc0628
                tokens.add(f"{prefix}0{digits}")            # ngc0628 variant
            return list(tokens)

        galaxy_tokens = build_galaxy_tokens(target_galaxy_name)

        def _unique_preserve_order(values):
            out = []
            seen = set()
            if isinstance(values, str):
                values = [values]
            for value in values:
                if value is None:
                    continue
                s = str(value).strip()
                if not s:
                    continue
                key = s.lower()
                if key in seen:
                    continue
                seen.add(key)
                out.append(s)
            return out

        def sed_filter_variants(filter_name: str) -> list[str]:
            key = str(filter_name or '').strip().upper()
            aliases = SED_FILTER_COLUMN_ALIASES.get(key, [])
            return _unique_preserve_order([filter_name, key] + aliases)

        def sed_mapping_get_ci(mapping, key, default=None):
            """Read profile mappings without depending on key capitalization."""
            if not isinstance(mapping, dict):
                return default
            if key in mapping:
                return mapping[key]
            wanted = str(key).strip().lower()
            for map_key, value in mapping.items():
                if str(map_key).strip().lower() == wanted:
                    return value
            return default

        def resolve_sed_filter_wavelength(filter_name: str) -> float:
            for variant in sed_filter_variants(filter_name):
                wave = sed_mapping_get_ci(SED_FILTER_WAVELENGTH_BY_NAME, variant)
                if wave is not None:
                    return float(wave)
            return float('nan')

        def canonical_sed_filter_name(filter_name: str) -> str:
            key = str(filter_name or '').strip().upper()
            return str(sed_mapping_get_ci(SED_CANONICAL_FILTER_NAME, key, key))

        def resolve_sed_cutout_wavelength(filter_name: str, fallback: float) -> float:
            canonical = canonical_sed_filter_name(filter_name)
            return float(sed_mapping_get_ci(SED_CUTOUT_WAVELENGTH_BY_FILTER, canonical, fallback))

        def resolve_sed_cutout_x_offset(filter_name: str, index: int) -> float:
            canonical = canonical_sed_filter_name(filter_name)
            mapped_offset = sed_mapping_get_ci(SED_CUTOUT_X_OFFSET_BY_FILTER, canonical)
            if mapped_offset is not None:
                return float(mapped_offset)
            return float(SED_X_OFFSETS[index]) if index < len(SED_X_OFFSETS) else 0.0

        def resolve_existing_column(candidates):
            for c in candidates:
                key = str(c).lower()
                if key in available_cols_by_lower:
                    return available_cols_by_lower[key]
            return None

        def build_sed_flux_candidates(filter_name: str):
            candidates = []
            for variant in sed_filter_variants(filter_name):
                candidates.extend([
                    SED_FLUX_COLUMN_TEMPLATE.format(filter=variant),
                    f"flux_{variant}",
                    f"PHANGS_{variant}_mJy",
                    f"PHANGS_{variant}_mJy_TOT",
                ])
            return _unique_preserve_order(candidates)

        def build_sed_err_candidates(filter_name: str):
            candidates = []
            for variant in sed_filter_variants(filter_name):
                candidates.extend([
                    SED_ERR_COLUMN_TEMPLATE.format(filter=variant),
                    f"er_flux_{variant}",
                    f"PHANGS_{variant}_mJy_ERR",
                    f"PHANGS_{variant}_mJy_TOT_ERR",
                ])
            return _unique_preserve_order(candidates)

        def build_sed_bkg_candidates(filter_name: str):
            return _unique_preserve_order(
                SED_BKG_COLUMN_TEMPLATE.format(filter=variant)
                for variant in sed_filter_variants(filter_name)
            )

        def resolve_cigale_flux(group: str, filter_name: str) -> float:
            try:
                for variant in sed_filter_variants(filter_name):
                    for pattern in SED_CIGALE_COLUMN_PATTERNS.get(group, []):
                        col = resolve_existing_column([pattern.format(filter=variant)])
                        if col:
                            return float(closest_obj[col]) * SED_CIGALE_MULTIPLIER
            except Exception:
                pass
            return np.nan

        def sed_filter_matches_any(filter_name: str, target_filters) -> bool:
            filter_keys = {str(v).upper() for v in sed_filter_variants(filter_name)}
            target_keys = set()
            for target in target_filters:
                target_keys.update(str(v).upper() for v in sed_filter_variants(target))
            return bool(filter_keys & target_keys)

        def sed_filter_is_in_plot_range(filter_name: str) -> bool:
            wavelength = resolve_sed_filter_wavelength(filter_name)
            return (
                np.isfinite(wavelength)
                and float(SED_X_LIM_MIN) <= wavelength <= float(SED_X_LIM_MAX)
            )

        # Keep points and cutouts consistent with the configured wavelength range.
        sed_hst_filters = [
            f for f in _unique_preserve_order(SED_HST_FILTERS)
            if sed_filter_is_in_plot_range(f)
        ]
        sed_nircam_filters = [
            f for f in _unique_preserve_order(SED_JWST_NIRCAM_FILTERS)
            if sed_filter_is_in_plot_range(f)
        ]
        sed_miri_filters = [
            f for f in _unique_preserve_order(SED_JWST_MIRI_FILTERS)
            if sed_filter_is_in_plot_range(f)
        ]
        sed_filter_names = sed_hst_filters + sed_nircam_filters + sed_miri_filters
        sed_filter_wavelengths = [resolve_sed_filter_wavelength(f) for f in sed_filter_names]

        # 4) Gather fluxes
        sed_fluxes, sed_fluxes_err, sed_fluxes_cigale, sed_fluxes_total = [], [], [], []

        for filter_name in sed_hst_filters:
            # Resolve flux/error columns from multiple naming variants
            flux_candidates = build_sed_flux_candidates(filter_name)
            err_candidates = build_sed_err_candidates(filter_name)
            bkg_candidates = build_sed_bkg_candidates(filter_name)
            flux_column = resolve_existing_column(flux_candidates)
            bkg_column = resolve_existing_column(bkg_candidates)
            err_column = resolve_existing_column(err_candidates)

            flux_val = float(closest_obj[flux_column]) if flux_column else np.nan
            sed_fluxes.append(flux_val)
            if bkg_column:
                sed_fluxes_total.append(flux_val + float(closest_obj[bkg_column]))
            else:
                sed_fluxes_total.append(np.nan)
            sed_fluxes_err.append(float(closest_obj[err_column]) if err_column else np.nan)
            sed_fluxes_cigale.append(resolve_cigale_flux('HST', filter_name))

        for filter_name in sed_nircam_filters:
            # Resolve flux/error columns from multiple naming variants
            flux_candidates = build_sed_flux_candidates(filter_name)
            err_candidates = build_sed_err_candidates(filter_name)
            bkg_candidates = build_sed_bkg_candidates(filter_name)
            flux_column = resolve_existing_column(flux_candidates)
            bkg_column = resolve_existing_column(bkg_candidates)
            err_column = resolve_existing_column(err_candidates)

            flux_val = float(closest_obj[flux_column]) if flux_column else np.nan
            sed_fluxes.append(flux_val)
            if bkg_column:
                sed_fluxes_total.append(flux_val + float(closest_obj[bkg_column]))
            else:
                sed_fluxes_total.append(np.nan)
            sed_fluxes_err.append(float(closest_obj[err_column]) if err_column else np.nan)
            sed_fluxes_cigale.append(resolve_cigale_flux('NIRCAM', filter_name))

        for filter_name in sed_miri_filters:
            # Resolve flux/error columns from multiple naming variants
            flux_candidates = build_sed_flux_candidates(filter_name)
            err_candidates = build_sed_err_candidates(filter_name)
            bkg_candidates = build_sed_bkg_candidates(filter_name)
            flux_column = resolve_existing_column(flux_candidates)
            bkg_column = resolve_existing_column(bkg_candidates)
            err_column = resolve_existing_column(err_candidates)

            flux_val = float(closest_obj[flux_column]) if flux_column else np.nan
            sed_fluxes.append(flux_val)
            if bkg_column:
                sed_fluxes_total.append(flux_val + float(closest_obj[bkg_column]))
            else:
                sed_fluxes_total.append(np.nan)
            sed_fluxes_err.append(float(closest_obj[err_column]) if err_column else np.nan)
            sed_fluxes_cigale.append(resolve_cigale_flux('MIRI', filter_name))

        # 5) Plot

                # ============================================================
        # FULL CIGALE BEST-FIT SED COMPONENTS
        # ============================================================
        
        cigale_wave = None
        cigale_total = None
        cigale_stellar = None
        cigale_nebular = None
        
        
        def get_model_array(column_name):
            """Read one vector-valued best_model column from closest_obj."""
            try:
                col = resolve_existing_column([column_name])
        
                if col is None:
                    return None
        
                return np.asarray(
                    closest_obj[col],
                    dtype=float
                )
        
            except Exception:
                return None
        
        
        def llambda_to_ujy(llambda, wavelength_nm, distance_mpc):
            """
            Convert L_lambda [W / nm] to F_nu [microJy].
        
            wavelength_nm : nm
            distance_mpc  : Mpc
            """
        
            c = 299792458.0
        
            D_m = distance_mpc * 3.085677581491367e22
        
            wavelength_m = wavelength_nm * 1e-9
        
            # L_lambda [W/nm] -> F_lambda [W/m^2/nm]
            f_lambda_nm = llambda / (
                4.0 * np.pi * D_m**2
            )
        
            # W/m^2/nm -> W/m^2/m
            f_lambda_m = f_lambda_nm * 1e9
        
            # F_lambda -> F_nu
            f_nu = (
                f_lambda_m
                * wavelength_m**2
                / c
            )
        
            # W/m^2/Hz -> microJy
            return f_nu / 1e-32
        
        
        try:
        
            # --------------------------------------------------------
            # wavelength
            # --------------------------------------------------------
        
            wave_nm = get_model_array(
                "best_model_wavelength"
            )
        
            total_mjy = get_model_array(
                "best_model_Fnu"
            )
        
        
            # --------------------------------------------------------
            # Stellar components
            # --------------------------------------------------------
        
            stellar_old = get_model_array(
                "best_model_stellar.old"
            )
        
            stellar_young = get_model_array(
                "best_model_stellar.young"
            )
        
            att_stellar_old = get_model_array(
                "best_model_attenuation.stellar.old"
            )
        
            att_stellar_young = get_model_array(
                "best_model_attenuation.stellar.young"
            )
        
        
            # --------------------------------------------------------
            # Nebular components
            # --------------------------------------------------------
        
            neb_old = get_model_array(
                "best_model_nebular.emission_old"
            )
        
            neb_young = get_model_array(
                "best_model_nebular.emission_young"
            )
        
            att_neb_old = get_model_array(
                "best_model_attenuation.nebular.emission_old"
            )
        
            att_neb_young = get_model_array(
                "best_model_attenuation.nebular.emission_young"
            )
        
        
            # --------------------------------------------------------
            # Distance
            # --------------------------------------------------------
        
            distance_col = resolve_existing_column([
                "D",
                "distance",
                "distance_mpc",
                "dist_mpc"
            ])
        
            if distance_col is None:
                raise ValueError(
                    "Could not find galaxy distance column."
                )
        
            distance_mpc = float(
                closest_obj[distance_col]
            )
        
        
            # --------------------------------------------------------
            # Build components in L_lambda
            # --------------------------------------------------------
        
            stellar_llambda = (
                stellar_old
                + stellar_young
                + att_stellar_old
                + att_stellar_young
            )
        
            nebular_llambda = (
                neb_old
                + neb_young
                + att_neb_old
                + att_neb_young
            )
        
        
            # --------------------------------------------------------
            # Convert wavelength nm -> micron
            # --------------------------------------------------------
        
            cigale_wave = wave_nm / 1000.0
        
        
            # --------------------------------------------------------
            # Total is already Fnu in mJy
            # --------------------------------------------------------
        
            cigale_total = (
                total_mjy
                * SED_CIGALE_MULTIPLIER
            )
        
        
            # --------------------------------------------------------
            # Components are L_lambda, convert to microJy
            # --------------------------------------------------------
        
            cigale_stellar = llambda_to_ujy(
                stellar_llambda,
                wave_nm,
                distance_mpc
            )
        
            cigale_nebular = llambda_to_ujy(
                nebular_llambda,
                wave_nm,
                distance_mpc
            )
        
        
            # --------------------------------------------------------
            # Restrict to visible SED range
            # --------------------------------------------------------
        
            good = (
                np.isfinite(cigale_wave)
                & (cigale_wave >= SED_X_LIM_MIN)
                & (cigale_wave <= SED_X_LIM_MAX)
            )
            
            cigale_wave = cigale_wave[good]
            cigale_total = cigale_total[good]
            cigale_stellar = cigale_stellar[good]
            cigale_nebular = cigale_nebular[good]
            
            
            # --------------------------------------------------------
            # IMPORTANT: sort by wavelength
            # --------------------------------------------------------
            
            order = np.argsort(cigale_wave)
            
            cigale_wave = cigale_wave[order]
            cigale_total = cigale_total[order]
            cigale_stellar = cigale_stellar[order]
            cigale_nebular = cigale_nebular[order]
        
        except Exception as e:
        
            print(
                f"[SED] Could not prepare CIGALE model components: {e}"
            )
        
            cigale_wave = None
            cigale_total = None
            cigale_stellar = None
            cigale_nebular = None
        # Keep every filter cutout in one automatically spaced horizontal row.
        # Large profiles widen the figure instead of relying on SED_X_OFFSETS.
        sed_cutout_count = max(1, len(sed_filter_names))
        sed_cutout_columns = sed_cutout_count
        sed_cutout_rows = 1
        sed_figure_width = max(float(SED_FIGURE_SIZE_WIDTH), 0.55 * sed_cutout_count)
        sed_figure_height = max(float(SED_FIGURE_SIZE_HEIGHT), 4.2)
        sed_grid_left, sed_grid_right = 0.075, 0.985
        sed_grid_top = 0.975
        sed_grid_height = 0.16
        sed_grid_bottom = sed_grid_top - sed_grid_height
        sed_plot_bottom = 0.16
        sed_plot_top = sed_grid_bottom - 0.005

        fig = plt.figure(figsize=(sed_figure_width, sed_figure_height))
        ax = fig.add_axes([
            0.075,
            sed_plot_bottom,
            0.91,
            max(0.28, sed_plot_top - sed_plot_bottom),
        ])

        def create_sed_cutout_axes(index: int):
            """Create one non-overlapping panel in the single cutout row."""
            row = int(index) // sed_cutout_columns
            col = int(index) % sed_cutout_columns
            cell_width = (sed_grid_right - sed_grid_left) / sed_cutout_columns
            cell_height = sed_grid_height / sed_cutout_rows
            gap_x = min(0.006, cell_width * 0.08)
            gap_y = min(0.025, cell_height * 0.18)
            panel_width = max(0.01, cell_width - gap_x)
            panel_height = max(0.01, cell_height - gap_y)
            panel_x = sed_grid_left + col * cell_width + gap_x / 2
            panel_y = sed_grid_top - (row + 1) * cell_height + gap_y / 2
            return fig.add_axes([panel_x, panel_y, panel_width, panel_height])

        def create_sed_rgb_axes(x_position: float, y_position: float):
            """Create an RGB inset using the live profile position settings."""
            return inset_axes(
                ax,
                width=SED_RGB_WIDTH,
                height=SED_RGB_HEIGHT,
                loc='center',
                bbox_to_anchor=(
                    float(x_position),
                    float(y_position)-0.16,
                    SED_RGB_BBOX_SIZE,
                    SED_RGB_BBOX_SIZE,
                ),
                bbox_transform=fig.transFigure,
            )

        # Ensure main plot renders above inset RGB panels without hiding them
        ax.set_zorder(3)
        ax.set_facecolor('none')

        # Determine y-scale based on data positivity; log requires positives
        def _finite_pos(v):
            try:
                return (v is not None) and np.isfinite(v) and (float(v) > 0.0)
            except Exception:
                return False

        all_values = []
        for arr in (sed_fluxes, sed_fluxes_total, sed_fluxes_cigale):
            all_values.extend([v for v in arr if v is not None and np.isfinite(v)])
        has_positive = any(_finite_pos(v) for v in all_values)
        yscale_mode = 'log' if has_positive else 'linear'

        # For log scale, suppress non-positive/invalid values so Matplotlib ignores them
        def _sanitize_for_scale(values, yscale):
            out = []
            for v in values:
                if v is None or (not np.isfinite(v)):
                    out.append(np.nan)
                elif yscale == 'log' and not (v > 0):
                    out.append(np.nan)
                else:
                    out.append(float(v))
            return out

        y_total_plot = _sanitize_for_scale(sed_fluxes_total, yscale_mode)
        y_bkg_plot = _sanitize_for_scale(sed_fluxes, yscale_mode)
        y_cigale_plot = _sanitize_for_scale(sed_fluxes_cigale, yscale_mode)

        # Sanitize error bars: non-finite -> NaN, negatives -> abs, drop where y invalid or non-positive for log
        def _sanitize_yerr(err_values, y_values, yscale):
            out = []
            for e, y in zip(err_values, y_values):
                if y is None or (not np.isfinite(y)):
                    out.append(np.nan)
                    continue
                if yscale == 'log' and not (y > 0):
                    out.append(np.nan)
                    continue
                if e is None or (not np.isfinite(e)):
                    out.append(np.nan)
                    continue
                try:
                    out.append(abs(float(e)))
                except Exception:
                    out.append(np.nan)
            return out

        yerr_total_plot = _sanitize_yerr(sed_fluxes_err, y_total_plot, yscale_mode)
        yerr_bkg_plot = _sanitize_yerr(sed_fluxes_err, y_bkg_plot, yscale_mode)

        # Plot series conditionally
        try:
            if any(np.isfinite(y_total_plot)):
                ax.errorbar(
                    sed_filter_wavelengths,
                    y_total_plot,
                    yerr=yerr_total_plot,
                    fmt=SED_MARKER_FMT,
                    ecolor=SED_ERRORBAR_ECOLOR,
                    color=SED_OBS_COLOR,
                    label=SED_OBS_LABEL,
                    alpha=SED_ALPHA,
                    markersize=SED_MARKERSIZE,
                    capsize=SED_CAPSIZE,
                    zorder=10,
                )
            if any(np.isfinite(y_bkg_plot)):
                ax.errorbar(
                    sed_filter_wavelengths,
                    y_bkg_plot,
                    yerr=yerr_bkg_plot,
                    fmt=SED_MARKER_FMT,
                    ecolor=SED_ERRORBAR_ECOLOR,
                    color=SED_BKG_SUB_COLOR,
                    label=SED_BKG_SUB_LABEL,
                    markersize=SED_MARKERSIZE,
                    capsize=SED_CAPSIZE,
                    zorder=10,
                    alpha=SED_ALPHA,
                )
        
            if cigale_wave is not None:
            
                good_total = (
                    np.isfinite(cigale_total)
                    & (cigale_total > 0)
                )
            
                ax.plot(
                    cigale_wave[good_total],
                    cigale_total[good_total],
                    color='red',
                    linewidth=1,
                    alpha=0.9,
                    label='CIGALE Total',
                    zorder=7
                )
            
            
                # Attenuated stellar emission
                good_stellar = (
                    np.isfinite(cigale_stellar)
                    & (cigale_stellar > 0)
                )
            
                ax.plot(
                    cigale_wave[good_stellar],
                    cigale_stellar[good_stellar],
                    linestyle='--',
                    linewidth=0.9,
                    alpha=0.8,
                    label='',
                    zorder=6
                )
            
            
                # Attenuated nebular emission
                good_nebular = (
                    np.isfinite(cigale_nebular)
                    & (cigale_nebular > 0)
                )
            
                ax.plot(
                    cigale_wave[good_nebular],
                    cigale_nebular[good_nebular],
                    linestyle=':',
                    linewidth=0.9,
                    alpha=0.8,
                    label='',
                    zorder=6
                )
            
            
            # ============================================================
            # CIGALE SYNTHETIC PHOTOMETRY
            # ============================================================
            
            if any(np.isfinite(y_cigale_plot)):
            
                ax.scatter(
                    sed_filter_wavelengths,
                    y_cigale_plot,
                    marker='s',
                    facecolors='none',
                    edgecolors='red',
                    linewidths=1.5,
                    s=max(
                        60,
                        SED_MARKERSIZE * 3
                    ),
                    label='_nolegend_',
                    zorder=12
                )
        except Exception:
            # Fallback minimal plot to avoid total failure
            if any(np.isfinite(y_bkg_plot)):
                ax.errorbar(
                    sed_filter_wavelengths,
                    y_bkg_plot,
                    yerr=yerr_bkg_plot,
                    fmt=SED_MARKER_FMT,
                    ecolor=SED_ERRORBAR_ECOLOR,
                    color=SED_BKG_SUB_COLOR,
                    label=SED_BKG_SUB_LABEL,
                    markersize=SED_MARKERSIZE,
                    capsize=SED_CAPSIZE,
                    zorder=10,
                    alpha=SED_ALPHA,
                )

        ax.set_xlabel(SED_X_LABEL, fontsize=SED_FONTSIZE_LABELS)
        ax.set_ylabel(SED_Y_LABEL, fontsize=SED_FONTSIZE_LABELS)
        ax.set_xscale(SED_XSCALE)
        ax.set_yscale(yscale_mode)
        ax.set_xticks(sed_filter_wavelengths)
        # Keep dense profiles readable without removing any plotted points.
        sed_tick_stride = max(1, int(np.ceil(len(sed_filter_wavelengths) / 14)))
        sed_tick_labels = [
            SED_XTICK_LABEL_FORMAT.format(w=w)
            if (i % sed_tick_stride == 0 or i == len(sed_filter_wavelengths) - 1)
            else ""
            for i, w in enumerate(sed_filter_wavelengths)
        ]
        sed_tick_rotation = max(
            float(SED_XTICK_ROTATION_DEGREES),
            60.0 if sed_cutout_count > 16 else 45.0,
        )
        sed_tick_fontsize = min(
            float(SED_FONTSIZE_TICKS),
            8.0 if sed_cutout_count > 16 else 9.0,
        )
        ax.set_xticklabels(
            sed_tick_labels,
            rotation=sed_tick_rotation,
            fontsize=sed_tick_fontsize,
            ha="right",
        )
        ax.set_xlim(SED_X_LIM_MIN, SED_X_LIM_MAX)

        # Only add legend if there are visible labeled artists
        try:
            handles, labels = ax.get_legend_handles_labels()
            if any(lbl and not str(lbl).startswith('_') for lbl in labels):
                legend= ax.legend(loc=SED_LEGEND_LOC, bbox_to_anchor=SED_LEGEND_BBOX_ANCHOR,        facecolor="white",
        framealpha=1.0,
        edgecolor="gray")
                legend.set_zorder(100)

        except Exception:
            pass

        bbox = dict(
            boxstyle=SED_INFO_BOX_BOXSTYLE,
            facecolor=SED_INFO_BOX_FACE_COLOR,
            alpha=1.0,
            edgecolor="gray"
        )
        
        galaxy_name_display = (
            str(closest_obj.get(SED_COL_GALAXY)).upper()
            if SED_COL_GALAXY in available_cols
            else target_galaxy_name.upper()
        )
        
        info_text = ax.text(
            SED_INFO_BOX_X,
            SED_INFO_BOX_Y,
            f"Galaxy: {galaxy_name_display}\n"
            f"RA: {ra:.4f}, DEC: {dec:.4f}",
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            fontsize=SED_FONTSIZE_INFO,
            bbox=bbox,
            zorder=1000
        )

        fig.canvas.draw()
        transform = ax.transAxes.inverted()

        # 6) File search (recursive + tokens)
        base_dir = FILES_DIRECTORY
        filter_patterns = {}
        for filter_name in sed_filter_names:
            needles = _unique_preserve_order(
                [str(v).lower() for v in sed_filter_variants(filter_name)]
                + SED_FILTER_ALIASES.get(str(filter_name).upper(), [])
            )
            # Single-letter shorthand filters (U/B/V/I) are valid catalog columns, but
            # too broad for filename globbing; they match words like "subtracted" or "broad".
            needles = [nd for nd in needles if len(nd) > 1]
            needles = sorted(needles, key=len, reverse=True)
            patterns = []
            # Search galaxy-specific files first. If a target galaxy is known, do not
            # let a top-level file for another galaxy win before recursive matches run.
            for tok in galaxy_tokens:
                for nd in needles:
                    for tmpl in SED_FILE_SEARCH_PATTERNS:
                        patterns.append(tmpl.format(base_dir=base_dir, needle=f"{tok}*{nd}"))
            if not galaxy_tokens:
                for nd in needles:
                    for tmpl in SED_FILE_SEARCH_PATTERNS:
                        patterns.append(tmpl.format(base_dir=base_dir, needle=nd))
            filter_patterns[filter_name] = patterns

        from concurrent.futures import ThreadPoolExecutor, as_completed
        import threading, glob, os

        file_matches = {}
        file_lock = threading.Lock()

        def find_files_for_filter(filter_name, patterns):
            for pattern in patterns:
                matches = glob.glob(pattern, recursive=True)
                if not matches:
                    continue
                # Exclude any matches from uploads directory
                matches = [
                    f for f in matches
                    if ('/files/uploads/' not in str(f).replace('\\', '/').lower() and '/uploads/' not in str(f).replace('\\', '/').lower())
                ]
                if not matches:
                    continue
                if sed_filter_matches_any(filter_name, SED_HST_GREEN_FILTER + SED_HST_RED_FILTERS):
                    matches = [
                        f for f in matches
                        if not any(t in os.path.basename(f).lower() for t in SED_EXCLUDED_HA_TOKENS_FOR_CONTINUUM)
                    ]
                    if not matches:
                        continue
                if galaxy_tokens:
                    prioritized = [f for f in matches if any(tok in f.lower() for tok in galaxy_tokens)]
                    if not prioritized:
                        continue
                    chosen = prioritized
                else:
                    chosen = matches
                with file_lock:
                    if filter_name not in file_matches and chosen:
                        file_matches[filter_name] = chosen[0]
                        return

        with ThreadPoolExecutor(max_workers=SED_MAX_WORKERS_FILES) as executor:
            futures = [executor.submit(find_files_for_filter, fn, pats) for fn, pats in filter_patterns.items()]
            try:
                for fut in as_completed(futures, timeout=FIND_FILES_TIMEOUT):
                    try:
                        fut.result()
                    except Exception:
                        continue
            except Exception as _timeout:
                # If file discovery takes too long, proceed with whatever has been found so far
                try:
                    print(f"[SED] File search timed out after {FIND_FILES_TIMEOUT}s; proceeding with partial matches.")
                except Exception:
                    pass

        # If we still don't know the galaxy (common for uploaded catalogs), infer it from the currently loaded FITS file.
        try:
            if (not target_galaxy_name) or (str(target_galaxy_name).strip().lower() in ("unknown", "unknowngalaxy", str(SED_DEFAULT_GALAXY_NAME).strip().lower())):
                fits_path = ""
                try:
                    session = getattr(request.state, "session", None)
                    fits_path = (session.data.get("current_fits_file") if session is not None else "") or ""
                except Exception:
                    fits_path = ""
                if fits_path:
                    import re as _re
                    from pathlib import Path as _Path
                    base_name2 = _Path(str(fits_path)).name.lower()
                    parent_name2 = _Path(str(fits_path)).parent.name.lower()
                    for candidate_name in [parent_name2, base_name2]:
                        m2 = _re.search(r"(?<![a-z0-9])(ngc|ic|m|ugc|eso|pgc|arp)\s*0*(\d+)[a-z]*?(?=[^a-z0-9]|$)", candidate_name, _re.IGNORECASE)
                        if m2:
                            prefix, digits = m2.group(1).lower(), m2.group(2)
                            if prefix in ['ngc', 'ic']:
                                target_galaxy_name = f"{prefix.upper()}{digits.zfill(4)}"
                            elif prefix == 'm':
                                target_galaxy_name = f"M{digits}"
                            else:
                                target_galaxy_name = f"{prefix.upper()}{digits}"
                            print(f"[SED] Galaxy inferred from current FITS path: {target_galaxy_name}")
                            break
        except Exception:
            pass

        if target_galaxy_name and target_galaxy_name != SED_DEFAULT_GALAXY_NAME:
            print(f"Files found for galaxy '{target_galaxy_name}': {len(file_matches)} filters")
            for fn, fp in file_matches.items():
                mark = "galaxy-specific" if any(tok in fp.lower() for tok in galaxy_tokens) else "generic"
                print(f"  {fn}: {fp} ({mark})")

        # 7) Cutouts
        nircam_cutouts, miri_cutouts, hst_cutouts = {}, {}, {}
        nircam_header = miri_header = hst_header = None
        rgbsss = []          # CO data
        rgbsss2 = []         # HST HA data

        def add_sed_no_data_inset(filter_name: str, wavelength: float, index: int, message: str = "No data"):
            try:
                ax_inset = create_sed_cutout_axes(index)
                ax_inset.imshow(np.zeros((12, 12)), origin='lower', cmap=SED_CUTOUT_CMAP, vmin=0, vmax=1)
                ax_inset.text(
                    0.5,
                    0.5,
                    message,
                    transform=ax_inset.transAxes,
                    ha='center',
                    va='center',
                    color='white',
                    fontsize=max(5, SED_FONTSIZE_TITLE - 1),
                    fontweight='bold',
                )
                ax_inset.set_title(filter_name, fontsize=SED_FONTSIZE_TITLE)
                ax_inset.axis('off')
            except Exception as e:
                print(f"Could not draw no-data inset for {filter_name}: {e}")

        for i, (wavelength, filter_name) in enumerate(zip(sed_filter_wavelengths, sed_filter_names)):
            cutout_wavelength = resolve_sed_cutout_wavelength(filter_name, wavelength)
            if filter_name not in file_matches:
                add_sed_no_data_inset(filter_name, wavelength, i)
                continue
            try:
                fits_file = file_matches[filter_name]
                print(f"Processing cutout for {filter_name} from {fits_file}")
                with fits.open(fits_file) as hdul:
                    image_hdu = next((h for h in hdul if (h.data is not None and hasattr(h.data, 'shape') and len(h.data.shape) >= 2)), None)
                    if image_hdu is None:
                        print(f"No valid image HDU found in {fits_file}")
                        add_sed_no_data_inset(filter_name, wavelength, i)
                        continue

                    prepared_header = _prepare_jwst_header_for_wcs(image_hdu.header)
                    wcs = WCS(prepared_header)
                    if not wcs.has_celestial:
                        print(f"No celestial WCS found for {filter_name}")
                        add_sed_no_data_inset(filter_name, wavelength, i)
                        continue

                    image_data = image_hdu.data
                    if len(image_data.shape) > 2:
                        image_data = image_data[0] if len(image_data.shape) == 3 else image_data[0, 0]

                    target_coord = SkyCoord(ra=ra*u.deg, dec=dec*u.deg)
                    cutout = Cutout2D(image_data, target_coord, SED_CUTOUT_SIZE_ARCSEC * u.arcsec, wcs=wcs)

                    cutout_data = cutout.data.copy()
                    cutout_data[np.isnan(cutout_data)] = 0
                    cutout_data[np.isinf(cutout_data)] = 0

                    ax_inset = create_sed_cutout_axes(i)

                    # Determine instrument group and percentile, then resolve norm mode
                    if filter_name in sed_nircam_filters:
                        group = 'NIRCAM'
                        vmax_pct = SED_NIRCAM_MIRI_CUTOUT_DISPLAY_MAX_PERCENTILE
                    elif filter_name in sed_miri_filters:
                        group = 'MIRI'
                        vmax_pct = SED_NIRCAM_MIRI_CUTOUT_DISPLAY_MAX_PERCENTILE
                    else:
                        group = 'HST'
                        vmax_pct = SED_HST_CUTOUT_DISPLAY_MAX_PERCENTILE

                    norm_mode = resolve_sed_norm_mode_for_filter(filter_name, default_group=group)
                    norm = build_sed_norm(norm_mode, vmax_pct, cutout_data)
                    print(f"Using norm: {norm}, group: {group}, filter: {filter_name}")

                    if norm is None:
                        ax_inset.imshow(
                            cutout_data,
                            origin='lower',
                            cmap=SED_CUTOUT_CMAP,
                            vmin=0,
                            vmax=np.percentile(cutout_data, vmax_pct),
                        )
                    else:
                        ax_inset.imshow(cutout_data, origin='lower', cmap=SED_CUTOUT_CMAP, norm=norm)

                    region_sky = CircleSkyRegion(center=target_coord, radius=SED_CIRCLE_RADIUS_ARCSEC * u.arcsec)
                    reg = region_sky.to_pixel(cutout.wcs); reg.plot(ax=ax_inset, color=CIRCLE_COLOR, lw=CIRCLE_LINEWIDTH)

                    ax_inset.set_title(filter_name, fontsize=SED_FONTSIZE_TITLE)
                    ax_inset.axis('off')

                    header = cutout.wcs.to_header()
                    header['NAXIS1'] = cutout.data.shape[1]
                    header['NAXIS2'] = cutout.data.shape[0]
                    header['NAXIS'] = 2

                    if filter_name == SED_NIRCAM_RED_FILTER:
                        nircam_cutouts['red'] = np.array(cutout_data); nircam_header = header.copy()
                    elif filter_name == SED_NIRCAM_GREEN_FILTER:
                        nircam_cutouts['green'] = np.array(cutout_data); nircam_header = nircam_header or header.copy()
                    elif filter_name == SED_NIRCAM_BLUE_FILTER:
                        nircam_cutouts['blue'] = np.array(cutout_data); nircam_header = nircam_header or header.copy()
                    elif sed_filter_matches_any(filter_name, SED_HST_RED_FILTERS):
                        hst_cutouts['red'] = np.array(cutout_data); hst_header = header.copy()
                    elif sed_filter_matches_any(filter_name, SED_HST_GREEN_FILTER):
                        hst_cutouts['green'] = np.array(cutout_data); hst_header = hst_header or header.copy()
                    elif sed_filter_matches_any(filter_name, SED_HST_BLUE_FILTER):
                        hst_cutouts['blue'] = np.array(cutout_data); hst_header = hst_header or header.copy()
                    elif filter_name == SED_MIRI_RED_FILTER:
                        miri_cutouts['red'] = np.array(cutout_data); miri_header = header.copy()
                    elif filter_name == SED_MIRI_GREEN_FILTER:
                        miri_cutouts['green'] = np.array(cutout_data); miri_header = miri_header or header.copy()
                    elif filter_name == SED_MIRI_BLUE_FILTER:
                        miri_cutouts['blue'] = np.array(cutout_data); miri_header = miri_header or header.copy()

            except Exception as e:
                print(f"Error processing {filter_name}: {e}")
                add_sed_no_data_inset(filter_name, wavelength, i)
                continue

        print(f"Total cutouts processed: {len(nircam_cutouts) + len(miri_cutouts) + len(hst_cutouts)}")

        # 8) H-alpha (recursive + tokens)
        ha_patterns = SED_HA_PATTERNS.copy()
        for tok in galaxy_tokens:
            for tmpl in SED_HA_TOKEN_EXTEND_TEMPLATES:
                ha_patterns.append(tmpl.format(base_dir=base_dir, token=tok))
        ha_files = []
        for pattern in ha_patterns:
            matches = glob.glob(pattern, recursive=True)
            if not matches:
                continue
            # Exclude uploads from HA candidates as well
            matches = [
                f for f in matches
                if ('/files/uploads/' not in str(f).replace('\\', '/').lower() and '/uploads/' not in str(f).replace('\\', '/').lower())
            ]
            if not matches:
                continue
            if galaxy_tokens:
                galaxy_matches = [f for f in matches if any(tok in f.lower() for tok in galaxy_tokens)]
                if galaxy_matches:
                    ha_files = galaxy_matches; break
            ha_files = matches; break

        if ha_files:
            try:
                ha_file = ha_files[0]
                print(f"Processing H-alpha file: {ha_file}")
                with fits.open(ha_file) as hdul:
                    for hdu in hdul:
                        if (hdu.data is None or not hasattr(hdu.data, 'shape') or len(hdu.data.shape) < 2):
                            continue
                        prepared_header = _prepare_jwst_header_for_wcs(hdu.header)
                        wcs = WCS(prepared_header)
                        if not wcs.has_celestial: continue
                        image_data = hdu.data
                        if len(image_data.shape) > 2:
                            image_data = image_data[0] if len(image_data.shape) == 3 else image_data[0, 0]
                        target_coord = SkyCoord(ra=ra*u.deg, dec=dec*u.deg)
                        cutout = Cutout2D(image_data, target_coord, SED_CUTOUT_SIZE_ARCSEC * u.arcsec, wcs=wcs)
                        cutout_data = cutout.data.copy()
                        cutout_data[np.isnan(cutout_data)] = 0
                        cutout_data[np.isinf(cutout_data)] = 0
                        x_norm, _ = transform.transform(ax.transData.transform((SED_HA_WAVELENGTH, 0)))
                        x_norm = max(min(x_norm, 1 - SED_INSET_RIGHT_MARGIN), 0.0); x_norm += SED_HA_X_OFFSET+0.03
                        ax_inset = inset_axes(ax, width=SED_INSET_WIDTH, height=SED_INSET_HEIGHT, loc='center',
                                             bbox_to_anchor=(x_norm, SED_HA_Y_POSITION-0.13, SED_INSET_BBOX_SIZE, SED_INSET_BBOX_SIZE),
                                             bbox_transform=fig.transFigure)
                        norm_mode = resolve_sed_norm_mode_for_filter('HA', default_group='HA')
                        norm = build_sed_norm(norm_mode, SED_HA_CUTOUT_DISPLAY_MAX_PERCENTILE, cutout_data)
                        print(f"Using norm: {norm}, filter: HA")

                        if norm is None:
                            ax_inset.imshow(
                                cutout_data,
                                origin='lower',
                                cmap=SED_CUTOUT_CMAP,
                                vmin=0,
                                vmax=np.percentile(cutout_data, SED_HA_CUTOUT_DISPLAY_MAX_PERCENTILE),
                            )
                        else:
                            ax_inset.imshow(cutout_data, origin='lower', cmap=SED_CUTOUT_CMAP, norm=norm)
                        region_sky = CircleSkyRegion(center=target_coord, radius=SED_CIRCLE_RADIUS_ARCSEC * u.arcsec)
                        reg = region_sky.to_pixel(cutout.wcs); reg.plot(ax=ax_inset, color=CIRCLE_COLOR, lw=CIRCLE_LINEWIDTH)
                        ax_inset.set_title(SED_HA_TITLE, fontsize=SED_FONTSIZE_TITLE)
                        ax_inset.axis('off')
                        break
            except Exception as e:
                print(f"Error processing HST Ha: {e}")


        # NIRCam RGB
        if len(nircam_cutouts) == 3 and nircam_header is not None:
            try:
                imgs_nircam = np.zeros((nircam_cutouts['red'].shape[1], nircam_cutouts['red'].shape[0], 3))
                imgs_nircam[:, :, 0] = linear(nircam_cutouts['red'], scale_min=np.percentile(nircam_cutouts['red'], SED_RGB_NIRCAM_COMPOSITE_MIN_PERCENTILE), scale_max=np.nanpercentile(nircam_cutouts['red'], SED_RGB_NIRCAM_COMPOSITE_MAX_PERCENTILE))
                imgs_nircam[:, :, 1] = linear(nircam_cutouts['green'], scale_min=np.percentile(nircam_cutouts['green'], SED_RGB_NIRCAM_COMPOSITE_MIN_PERCENTILE), scale_max=np.nanpercentile(nircam_cutouts['green'], SED_RGB_NIRCAM_COMPOSITE_MAX_PERCENTILE))
                imgs_nircam[:, :, 2] = linear(nircam_cutouts['blue'], scale_min=np.percentile(nircam_cutouts['blue'], SED_RGB_NIRCAM_COMPOSITE_MIN_PERCENTILE), scale_max=np.nanpercentile(nircam_cutouts['blue'], SED_RGB_NIRCAM_COMPOSITE_MAX_PERCENTILE))
                
                ax_nircam_rgb = create_sed_rgb_axes(SED_RGB_NIRCAM_X, SED_RGB_NIRCAM_Y)
                
                target_coord_sky = SkyCoord(ra=ra*u.deg, dec=dec*u.deg)
                region_sky_nircam = CircleSkyRegion(center=target_coord_sky, radius=SED_CIRCLE_RADIUS_ARCSEC * u.arcsec)
                reg_nircam = region_sky_nircam.to_pixel(WCS(nircam_header))
                reg_nircam.plot(ax=ax_nircam_rgb, color=CIRCLE_COLOR,lw=CIRCLE_LINEWIDTH)
                
                ax_nircam_rgb.imshow(imgs_nircam, origin='lower')
                ax_nircam_rgb.text(SED_RGB_TEXT_X, SED_RGB_TEXT_Y, SED_RGB_LABEL_NIRCAM, fontsize=SED_FONTSIZE_TITLE, color=SED_RGB_LABEL_COLOR,
                              transform=ax_nircam_rgb.transAxes, 
                              horizontalalignment='right', verticalalignment='bottom')
                ax_nircam_rgb.axis('off')
                print("NIRCam RGB composite created successfully")
            except Exception as e:
                print(f"Error creating NIRCam RGB: {e}")
        
        # MIRI RGB
        if len(miri_cutouts) == 3 and miri_header is not None:
            try:
                imgs_miri = np.zeros((miri_cutouts['red'].shape[1], miri_cutouts['red'].shape[0], 3))
                imgs_miri[:, :, 0] = linear(miri_cutouts['red'], scale_min=np.percentile(miri_cutouts['red'], SED_RGB_MIRI_COMPOSITE_MIN_PERCENTILE), scale_max=np.percentile(miri_cutouts['red'], SED_RGB_MIRI_COMPOSITE_MAX_PERCENTILE))
                imgs_miri[:, :, 1] = linear(miri_cutouts['green'], scale_min=np.percentile(miri_cutouts['green'], SED_RGB_MIRI_COMPOSITE_MIN_PERCENTILE), scale_max=np.percentile(miri_cutouts['green'], SED_RGB_MIRI_COMPOSITE_MAX_PERCENTILE))
                imgs_miri[:, :, 2] = linear(miri_cutouts['blue'], scale_min=np.percentile(miri_cutouts['blue'], SED_RGB_MIRI_COMPOSITE_MIN_PERCENTILE), scale_max=np.percentile(miri_cutouts['blue'], SED_RGB_MIRI_COMPOSITE_MAX_PERCENTILE))
                
                ax_miri_rgb = create_sed_rgb_axes(SED_RGB_MIRI_X+0.015, SED_RGB_MIRI_Y)
                
                target_coord_sky = SkyCoord(ra=ra*u.deg, dec=dec*u.deg)
                region_sky_miri = CircleSkyRegion(center=target_coord_sky, radius=SED_CIRCLE_RADIUS_ARCSEC * u.arcsec)
                reg_miri = region_sky_miri.to_pixel(WCS(miri_header))
                reg_miri.plot(ax=ax_miri_rgb, color=CIRCLE_COLOR,lw=CIRCLE_LINEWIDTH)
                
                ax_miri_rgb.imshow(imgs_miri, origin='lower')
                ax_miri_rgb.text(SED_RGB_TEXT_X_ALT, SED_RGB_TEXT_Y, SED_RGB_LABEL_MIRI, fontsize=SED_FONTSIZE_TITLE, color=SED_RGB_LABEL_COLOR,
                              transform=ax_miri_rgb.transAxes, 
                              horizontalalignment='right', verticalalignment='bottom')
                ax_miri_rgb.axis('off')
                
                # Add CO contours if available
                if len(rgbsss) > 0:
                    try:
                        smoothed_data_co = rgbsss[0]
                        smoothed_data_co[np.isnan(smoothed_data_co)] = 0
                        p50_co = np.percentile(smoothed_data_co, SED_CO_CONTOUR_LOW_LEVEL_PERCENTILE)
                        p60_co = np.percentile(smoothed_data_co, SED_CO_CONTOUR_MID_LEVEL_PERCENTILE)
                        p75_co = np.percentile(smoothed_data_co, SED_CO_CONTOUR_HIGH_LEVEL_PERCENTILE)
                        contour_levels_co = [p50_co, p60_co, p75_co]
                        ax_miri_rgb.contour(smoothed_data_co, levels=contour_levels_co, colors='white', 
                                          linewidths=SED_CONTOUR_LINEWIDTH, alpha=SED_CONTOUR_ALPHA)
                    except Exception as e:
                        print(f"Error adding CO contours: {e}")
                print("MIRI RGB composite created successfully")
            except Exception as e:
                print(f"Error creating MIRI RGB: {e}")
        
        # HST RGB
        if len(hst_cutouts) == 3 and hst_header is not None:
            try:
                imgs_hst = np.zeros((hst_cutouts['red'].shape[1], hst_cutouts['red'].shape[0], 3))
                imgs_hst[:, :, 0] = linear(hst_cutouts['red'], scale_min=np.percentile(hst_cutouts['red'], SED_RGB_HST_COMPOSITE_MIN_PERCENTILE), scale_max=np.percentile(hst_cutouts['red'], SED_RGB_HST_COMPOSITE_MAX_PERCENTILE))
                imgs_hst[:, :, 1] = linear(hst_cutouts['green'], scale_min=np.percentile(hst_cutouts['green'], SED_RGB_HST_COMPOSITE_MIN_PERCENTILE), scale_max=np.percentile(hst_cutouts['green'], SED_RGB_HST_COMPOSITE_MAX_PERCENTILE))
                imgs_hst[:, :, 2] = linear(hst_cutouts['blue'], scale_min=np.percentile(hst_cutouts['blue'], SED_RGB_HST_COMPOSITE_MIN_PERCENTILE), scale_max=np.percentile(hst_cutouts['blue'], SED_RGB_HST_COMPOSITE_MAX_PERCENTILE))
                
                ax_hst_rgb = create_sed_rgb_axes(SED_RGB_HST_X, SED_RGB_HST_Y-0.007)
                
                target_coord_sky = SkyCoord(ra=ra*u.deg, dec=dec*u.deg)
                region_sky_hst = CircleSkyRegion(center=target_coord_sky, radius=SED_CIRCLE_RADIUS_ARCSEC * u.arcsec)
                reg_hst = region_sky_hst.to_pixel(WCS(hst_header))
                reg_hst.plot(ax=ax_hst_rgb, color=CIRCLE_COLOR,lw=CIRCLE_LINEWIDTH)
                
                ax_hst_rgb.imshow(imgs_hst, origin='lower')
                ax_hst_rgb.text(SED_RGB_TEXT_X_ALT, SED_RGB_TEXT_Y, SED_RGB_LABEL_HST, fontsize=SED_FONTSIZE_TITLE, color=SED_RGB_LABEL_COLOR,
                              transform=ax_hst_rgb.transAxes, 
                              horizontalalignment='right', verticalalignment='bottom')
                ax_hst_rgb.axis('off')
                
                # Add HST HA contours if available
                if len(rgbsss2) > 0:
                    try:
                        from scipy.ndimage import gaussian_filter
                        smoothed_data_ha = gaussian_filter(rgbsss2[0], SED_GAUSSIAN_FILTER_SIGMA)
                        smoothed_data_ha[np.isnan(smoothed_data_ha)] = 0
                        p50_ha = np.percentile(smoothed_data_ha, SED_CO_CONTOUR_LOW_LEVEL_PERCENTILE)
                        p60_ha = np.percentile(smoothed_data_ha, SED_CO_CONTOUR_MID_LEVEL_PERCENTILE)
                        p75_ha = np.percentile(smoothed_data_ha, SED_HA_CONTOUR_HIGH_LEVEL_PERCENTILE)
                        contour_levels_ha = [p50_ha, p60_ha, p75_ha]
                        ax_hst_rgb.contour(smoothed_data_ha, levels=contour_levels_ha, colors='white', 
                                         linewidths=SED_CONTOUR_LINEWIDTH, alpha=SED_CONTOUR_ALPHA)
                    except Exception as e:
                        print(f"Error adding HST HA contours: {e}")
                print("HST RGB composite created successfully")
            except Exception as e:
                print(f"Error creating HST RGB: {e}")
        # 9) Save
        freeze_sed_inset_axes_for_save(fig, ax)
        # Axes positions are explicitly managed by the automatic SED layout.
        # tight_layout would move the main axis back into the cutout row.

        filename = SED_FILENAME_TEMPLATE.format(ra=ra, dec=dec)
        # Save into images/ under the current working directory (~/Neloura in the Qt app)
        image_dir = os.path.join(os.getcwd(), IMAGE_DIR)
        os.makedirs(image_dir, exist_ok=True)
        filepath = os.path.join(image_dir, filename)
        try:
            fig.savefig(filepath, format='png', dpi=SED_DPI, bbox_inches=SED_SAVEFIG_BBOX_INCHES)
        except ValueError as e_save:
            if "cannot convert float NaN to integer" not in str(e_save):
                raise
            print("[SED] Retrying save without tight bbox after Matplotlib NaN layout error.")
            freeze_sed_inset_axes_for_save(fig, ax)
            fig.savefig(filepath, format='png', dpi=SED_DPI, bbox_inches=None)
        plt.close(fig)

        if os.path.exists(filepath):
            print(f"SED file created successfully: {filepath} (size: {os.path.getsize(filepath)} bytes)")
        else:
            print(f"ERROR: SED file was not created at {filepath}")

        return JSONResponse(status_code=200, content={"message": "SED saved successfully", "url": f"/{IMAGE_DIR}/{filename}", "filename": filename})

    except Exception as e:
        import traceback
        print(f"Error saving SED: {e}")
        print(traceback.format_exc())
        return JSONResponse(status_code=500, content={"error": f"Failed to save SED: {str(e)}"})
@app.get("/source-properties/")
async def source_properties(
    request: Request,
    catalog_name: str,
    ra: Optional[float] = Query(None),
    dec: Optional[float] = Query(None),
    row_index: Optional[int] = Query(None, description="Direct table row index (0-based) for exact retrieval"),
    ra_col: Optional[str] = Query(None, description="Override RA column name"),
    dec_col: Optional[str] = Query(None, description="Override DEC column name"),
    size_col: Optional[str] = Query(None, description="Optional size/radius column name (unused here)"),
    tolerance_arcsec: Optional[float] = Query(
        None,
        description="Optional tolerance derived from region size (arcsec). If provided, allows nearest match within this tolerance when exact RA/Dec match fails.",
    ),
):
    """Per-session source properties; uses session-scoped catalog cache."""
    session = getattr(request.state, "session", None)
    if session is None:
        return JSONResponse(status_code=401, content={"error": "Missing session"})
    session_data = session.data

    try:
        session_catalogs = session_data.setdefault("loaded_catalogs", {})
        catalog_table = session_catalogs.get(catalog_name)
        if catalog_table is None:
            print(f"Catalog '{catalog_name}' not in session cache. Attempting to load as Astropy Table.")
            base_dir = Path(".").resolve()
            candidates = [
                (base_dir, base_dir / catalog_name),
                (base_dir / CATALOGS_DIRECTORY, base_dir / CATALOGS_DIRECTORY / catalog_name),
                (base_dir / UPLOADS_DIRECTORY, base_dir / UPLOADS_DIRECTORY / catalog_name),
                (base_dir / FILES_DIRECTORY, base_dir / FILES_DIRECTORY / catalog_name),
            ]
            found_dir = None
            for parent_dir, fullp in candidates:
                try:
                    if fullp.is_file():
                        found_dir = parent_dir
                        break
                except Exception:
                    continue
            probe_dir = found_dir if found_dir is not None else Path(CATALOGS_DIRECTORY)
            catalog_table = get_astropy_table_from_catalog(catalog_name, Path(probe_dir))
            if catalog_table is None:
                return JSONResponse(status_code=404, content={"error": f"Failed to load catalog '{catalog_name}' as Astropy Table."})
            session_catalogs[catalog_name] = catalog_table
            print(f"Cached Astropy Table for '{catalog_name}' in session.")

        # If caller provides a direct row index, return that row's full properties (all columns).
        # This is the fastest + most reliable way to show full properties after clicking a marker.
        if row_index is not None:
            try:
                ri = int(row_index)
            except Exception:
                return JSONResponse(status_code=400, content={"error": "row_index must be an integer"})
            if ri < 0 or ri >= len(catalog_table):
                return JSONResponse(status_code=404, content={"error": f"row_index out of range (0..{len(catalog_table)-1})"})
            closest_obj_row = catalog_table[ri]
            obj_dict = {}
            for col_name in catalog_table.colnames:
                value = closest_obj_row[col_name]
                processed_value = None
                if isinstance(value, u.Quantity):
                    num_val = value.value
                    if hasattr(num_val, 'item'):
                        processed_value = num_val.item()
                    else:
                        processed_value = num_val
                    if isinstance(processed_value, float) and (np.isnan(processed_value) or np.isinf(processed_value)):
                        processed_value = None
                elif isinstance(value, Time):
                    try:
                        processed_value = value.isot
                    except Exception:
                        processed_value = str(value)
                elif isinstance(value, SkyCoord):
                    try:
                        processed_value = f"RA:{value.ra.deg:.6f}, Dec:{value.dec.deg:.6f}"
                    except Exception:
                        processed_value = str(value)
                elif isinstance(value, (np.floating, np.integer, np.complexfloating)):
                    processed_value = None if (np.isnan(value) or np.isinf(value)) else value.item()
                elif isinstance(value, np.bool_):
                    processed_value = value.item()
                elif isinstance(value, np.ndarray):
                    if value.dtype.kind in 'fc':
                        temp_list = []
                        for x in value.flat:
                            if np.isnan(x) or np.isinf(x):
                                temp_list.append(None)
                            elif hasattr(x, 'item'):
                                temp_list.append(x.item())
                            else:
                                temp_list.append(x)
                        processed_value = temp_list
                    elif value.dtype.kind in ('S', 'U'):
                        processed_value = [item.decode('utf-8', 'replace') if isinstance(item, bytes) else str(item) for item in value.tolist()]
                    else:
                        processed_value = value.tolist()
                elif isinstance(value, bytes):
                    try:
                        processed_value = value.decode('utf-8', errors='replace')
                    except Exception:
                        processed_value = str(value)
                elif isinstance(value, float):
                    processed_value = None if (np.isnan(value) or np.isinf(value)) else value
                elif isinstance(value, (str, int, bool, list, dict)) or value is None:
                    processed_value = value
                else:
                    try:
                        processed_value = str(value)
                    except Exception as e_str_conv:
                        processed_value = f"Error converting value: {e_str_conv}"
                obj_dict[col_name] = processed_value
            return JSONResponse(status_code=200, content={"properties": obj_dict, "row_index": ri})

        if ra is None or dec is None:
            return JSONResponse(status_code=400, content={"error": "ra and dec are required unless row_index is provided"})

        available_cols_lower = {col.lower(): col for col in catalog_table.colnames}

        # Prefer explicit overrides from query params when valid
        ra_col_name = available_cols_lower.get((ra_col or '').lower()) if ra_col else None
        dec_col_name = available_cols_lower.get((dec_col or '').lower()) if dec_col else None

        # Fallback to default candidate lists
        if not ra_col_name:
            ra_col_name = next((available_cols_lower[name.lower()] for name in RA_COLUMN_NAMES if name.lower() in available_cols_lower), None)
        if not dec_col_name:
            dec_col_name = next((available_cols_lower[name.lower()] for name in DEC_COLUMN_NAMES if name.lower() in available_cols_lower), None)

        # Final fallback for known PHANGS naming
        if not ra_col_name:
            ra_col_name = available_cols_lower.get('phangs_ra')
        if not dec_col_name:
            dec_col_name = available_cols_lower.get('phangs_dec')

        if not ra_col_name or not dec_col_name:
            print(f"[source-properties] Could not resolve RA/DEC columns. Requested: ra_col={ra_col}, dec_col={dec_col}. Available: {list(catalog_table.colnames)[:10]} ...")
            return JSONResponse(status_code=400, content={"error": f"Could not find RA/DEC columns in catalog '{catalog_name}'."})

        # Robust RA/DEC normalization to degrees (supports sexagesimal strings, astropy quantities, radians, hours)
        def _parse_sexagesimal(s: str, is_ra: bool) -> float:
            try:
                import re
                txt = str(s).strip().lower()
                nums = re.findall(r'[+-]?\d+(?:\.\d+)?', txt)
                if not nums:
                    return float('nan')
                a0 = float(nums[0])
                a1 = float(nums[1]) if len(nums) > 1 else 0.0
                a2 = float(nums[2]) if len(nums) > 2 else 0.0
                sign = -1.0 if a0 < 0 else 1.0
                a0 = abs(a0)
                val = a0 + a1/60.0 + a2/3600.0
                if is_ra:
                    return sign * val * 15.0
                return sign * val
            except Exception:
                return float('nan')

        def _normalize_coord_value(val, is_ra: bool, col_name: str | None = None) -> float:
            try:
                # Astropy Quantity with angle units
                try:
                    from astropy import units as u
                    if hasattr(val, 'unit') and getattr(val, 'unit') is not None:
                        q = val
                        try:
                            return float(q.to(u.deg).value)
                        except Exception:
                            try:
                                return float((q.to(u.hourangle)).to(u.deg).value)
                            except Exception:
                                pass
                except Exception:
                    pass

                # Strings (sexagesimal or numeric)
                if isinstance(val, str):
                    out = _parse_sexagesimal(val, is_ra)
                    if np.isfinite(out):
                        return out
                    try:
                        v = float(val)
                    except Exception:
                        return float('nan')
                    val = v

                # numpy scalar -> python
                if hasattr(val, 'item'):
                    val = val.item()

                if isinstance(val, (int, float, np.number)):
                    v = float(val)
                    if not np.isfinite(v):
                        return float('nan')
                    # radians
                    if abs(v) <= (2*np.pi + 1e-6):
                        return v * (180.0/np.pi)
                    # hours for RA
                    if is_ra:
                        name = (col_name or '').lower()
                        if ('hms' in name) or ('hour' in name):
                            return v * 15.0
                    return v
            except Exception:
                return float('nan')
            return float('nan')

        # Exact match lookup (deterministic).
        #
        # Notes:
        # - We normalize RA to [0, 360) so -175deg matches 185deg.
        # - We match by rounding both catalog coords and query coords to a fixed precision.
        #   This makes matching stable across float formatting / JS round-trips while still being deterministic.
        MATCH_DECIMALS = 6  # degrees; ~0.36 arcsec

        def _norm_ra_deg(x: float) -> float:
            v = float(x)
            if not np.isfinite(v):
                return float('nan')
            v = v % 360.0
            if v < 0:
                v += 360.0
            return v

        try:
            exact_index = session_data.setdefault("catalog_exact_index", {})
            key = (catalog_name, ra_col_name, dec_col_name, int(len(catalog_table)), int(MATCH_DECIMALS))
            idx_entry = exact_index.get(key)
            if idx_entry is None:
                ra_col_data = catalog_table[ra_col_name]
                dec_col_data = catalog_table[dec_col_name]
                table_ra = np.array([_norm_ra_deg(_normalize_coord_value(v, True, ra_col_name)) for v in ra_col_data], dtype=float)
                table_dec = np.array([_normalize_coord_value(v, False, dec_col_name) for v in dec_col_data], dtype=float)

                lookup: dict[tuple[float, float], int] = {}
                for i in range(int(len(catalog_table))):
                    r = table_ra[i]
                    d = table_dec[i]
                    if not (np.isfinite(r) and np.isfinite(d)):
                        continue
                    k = (round(float(r), MATCH_DECIMALS), round(float(d), MATCH_DECIMALS))
                    # keep first occurrence on duplicates
                    if k not in lookup:
                        lookup[k] = i

                # Precompute unit vectors + optional KDTree for fast nearest lookup (used only when tolerance_arcsec is provided).
                ra_rad = np.radians(table_ra)
                dec_rad = np.radians(table_dec)
                cosd = np.cos(dec_rad)
                unit_xyz = np.column_stack((cosd * np.cos(ra_rad), cosd * np.sin(ra_rad), np.sin(dec_rad)))
                try:
                    from scipy.spatial import cKDTree
                    tree = cKDTree(unit_xyz)
                except Exception:
                    tree = None

                idx_entry = {"lookup": lookup, "ra_deg": table_ra, "dec_deg": table_dec, "unit_xyz": unit_xyz, "tree": tree}
                exact_index[key] = idx_entry

            q_ra = _norm_ra_deg(float(ra))
            q_dec = float(dec)
            q_key = (round(float(q_ra), MATCH_DECIMALS), round(float(q_dec), MATCH_DECIMALS))
            matched_idx = idx_entry["lookup"].get(q_key)
            if matched_idx is None:
                # Optional tolerance-based fallback (ONLY if caller supplies tolerance_arcsec)
                tol = float(tolerance_arcsec) if (tolerance_arcsec is not None and np.isfinite(tolerance_arcsec)) else None
                if tol is None or not (tol > 0):
                    return JSONResponse(
                        status_code=404,
                        content={
                            "error": f"No exact RA/Dec match in catalog '{catalog_name}'.",
                            "query_ra_deg_norm": q_ra,
                            "query_dec_deg": q_dec,
                            "match_decimals": MATCH_DECIMALS,
                        },
                    )

                q_ra_rad = np.radians(q_ra)
                q_dec_rad = np.radians(q_dec)
                q_vec = np.array([
                    np.cos(q_dec_rad) * np.cos(q_ra_rad),
                    np.cos(q_dec_rad) * np.sin(q_ra_rad),
                    np.sin(q_dec_rad),
                ])

                min_sep_arcsec = None
                nearest_idx = None
                if idx_entry.get("tree") is not None:
                    _, i_nn = idx_entry["tree"].query(q_vec, k=1)
                    nearest_idx = int(i_nn)
                    try:
                        dot = float(np.clip(np.dot(q_vec, idx_entry["unit_xyz"][nearest_idx]), -1.0, 1.0))
                        theta_rad = float(np.arccos(dot))
                        min_sep_arcsec = float(np.degrees(theta_rad) * 3600.0)
                    except Exception:
                        min_sep_arcsec = None
                else:
                    # Fallback (approx) in arcsec
                    ra_arr = idx_entry.get("ra_deg")
                    dec_arr = idx_entry.get("dec_deg")
                    if ra_arr is None or dec_arr is None:
                        return JSONResponse(status_code=500, content={"error": "Exact index missing RA/Dec arrays."})
                    ra_diff = np.abs(ra_arr - q_ra)
                    ra_diff = np.where(ra_diff > 180.0, 360.0 - ra_diff, ra_diff)
                    dec_diff = np.abs(dec_arr - q_dec)
                    dist_deg = np.sqrt((ra_diff * np.cos(np.radians(q_dec)))**2 + dec_diff**2)
                    if dist_deg.size:
                        nearest_idx = int(np.argmin(dist_deg))
                        min_sep_arcsec = float(dist_deg[nearest_idx] * 3600.0)

                if nearest_idx is not None and min_sep_arcsec is not None and min_sep_arcsec <= tol:
                    matched_idx = nearest_idx
                else:
                    return JSONResponse(
                        status_code=404,
                        content={
                            "error": f"No RA/Dec match within tolerance for catalog '{catalog_name}'.",
                            "query_ra_deg_norm": q_ra,
                            "query_dec_deg": q_dec,
                            "match_decimals": MATCH_DECIMALS,
                            "tolerance_arcsec": tol,
                            "min_sep_arcsec": min_sep_arcsec,
                        },
                    )
        except Exception as e_idx:
            return JSONResponse(status_code=500, content={"error": f"Exact-match lookup error: {str(e_idx)}"})

        closest_obj_row = catalog_table[int(matched_idx)]
        obj_dict = {}
        for col_name in catalog_table.colnames:
            value = closest_obj_row[col_name]
            processed_value = None
            if isinstance(value, u.Quantity):
                num_val = value.value
                if hasattr(num_val, 'item'):
                    processed_value = num_val.item()
                else:
                    processed_value = num_val
                if isinstance(processed_value, float) and (np.isnan(processed_value) or np.isinf(processed_value)):
                    processed_value = None
            elif isinstance(value, Time):
                try:
                    processed_value = value.isot
                except Exception:
                    processed_value = str(value)
            elif isinstance(value, SkyCoord):
                try:
                    processed_value = f"RA:{value.ra.deg:.6f}, Dec:{value.dec.deg:.6f}"
                except Exception:
                    processed_value = str(value)
            elif isinstance(value, (np.floating, np.integer, np.complexfloating)):
                processed_value = None if (np.isnan(value) or np.isinf(value)) else value.item()
            elif isinstance(value, np.bool_):
                processed_value = value.item()
            elif isinstance(value, np.ndarray):
                if value.dtype.kind in 'fc':
                    temp_list = []
                    for x in value.flat:
                        if np.isnan(x) or np.isinf(x):
                            temp_list.append(None)
                        elif hasattr(x, 'item'):
                            temp_list.append(x.item())
                        else:
                            temp_list.append(x)
                    processed_value = temp_list
                elif value.dtype.kind in ('S', 'U'):
                    processed_value = [item.decode('utf-8', 'replace') if isinstance(item, bytes) else str(item) for item in value.tolist()]
                else:
                    processed_value = value.tolist()
            elif isinstance(value, bytes):
                try:
                    processed_value = value.decode('utf-8', errors='replace')
                except Exception:
                    processed_value = str(value)
            elif isinstance(value, float):
                processed_value = None if (np.isnan(value) or np.isinf(value)) else value
            elif isinstance(value, (str, int, bool, list, dict)) or value is None:
                processed_value = value
            else:
                try:
                    processed_value = str(value)
                except Exception as e_str_conv:
                    processed_value = f"Error converting value: {e_str_conv}"
            obj_dict[col_name] = processed_value

        return JSONResponse(status_code=200, content={"properties": obj_dict})
    except Exception as e:
      return JSONResponse(status_code=500, content={"error": f"Failed to get source properties: {str(e)}"})

@app.post("/upload-fits/")
async def upload_fits_file(file: UploadFile = File(...)):
    """Upload a FITS file to the server."""
    try:
        # Create the 'uploads' directory if it doesn't exist
        uploads_dir = Path(UPLOADS_DIRECTORY)
        uploads_dir.mkdir(parents=True, exist_ok=True)
        
        # Generate a safe filename
        original_filename = file.filename
        safe_filename = re.sub(r'[^\w\-\.]', '_', original_filename)
        
        # Add timestamp to ensure uniqueness
        timestamp = int(time.time())
        filename_parts = safe_filename.split('.')
        if len(filename_parts) > 1:
            # Insert timestamp before the extension
            ext = filename_parts[-1]
            base = '.'.join(filename_parts[:-1])
            safe_filename = f"{base}_{timestamp}.{ext}"
        else:
            # No extension; append timestamp and default to .fits
            safe_filename = f"{safe_filename}_{timestamp}.fits"
        
        # Construct the file path
        file_path = uploads_dir / safe_filename
        
        # Write the file
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        
        # Return the relative path for loading
        return JSONResponse(content={
            "message": "File uploaded successfully",
            "filepath": f"uploads/{safe_filename}"
        })
    except Exception as e:
        import traceback
        print(f"Error uploading file: {e}")
        print(traceback.format_exc())
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to upload file: {str(e)}"}
        )
# Add this to your main.py file to improve the proxy functionality for NED

import aiohttp
import ssl
import xml.etree.ElementTree as ET
import certifi
from fastapi.responses import Response


import requests
import anyio
from fastapi import Request, Response, HTTPException
from urllib.parse import quote_plus
from urllib.parse import urlparse, unquote
from starlette.responses import StreamingResponse

# Make sure to import 'requests' and other necessary modules at the top of main.py

@app.get("/proxy-download/")
async def proxy_download(url: str):
    """
    More robust proxy that handles redirects and content types for general file downloads.
    This version uses the `requests` library for simplicity and robustness.
    """
    headers = {
        'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/107.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.9',
        'Accept-Language': 'en-US,en;q=0.9',
        'Referer': 'https://ned.ipac.caltech.edu/',
        'Connection': 'keep-alive',
        'Upgrade-Insecure-Requests': '1'
    }

    try:
        # Do NOT block the asyncio event loop with requests.get()
        response = await anyio.to_thread.run_sync(
            lambda: requests.get(
                url,
                headers=headers,
                timeout=PROXY_DOWNLOAD_TIMEOUT,
                allow_redirects=True,
                verify=False,
                stream=True,
            )
        )
        response.raise_for_status()

        # Get content length for progress tracking
        content_length = response.headers.get('Content-Length')
        headers = {'Content-Length': content_length} if content_length else {}
        
        # For HTML content from NED, it must be returned as plain text for the frontend parser
        media_type = response.headers.get('Content-Type', 'application/octet-stream')
        if 'text/html' in media_type:
            # Not streamed as we need to parse it on the frontend
            return Response(content=response.content, media_type="text/plain")

        # For FITS or other files, stream the response
        # Try to provide a sensible filename with .fits extension when missing
        try:
            disp = response.headers.get('Content-Disposition', '')
            filename = None
            if 'filename=' in disp:
                # naive parse
                parts = disp.split('filename=')
                if len(parts) > 1:
                    filename = parts[1].strip('"; ')
            if not filename:
                parsed = urlparse(url)
                path_name = os.path.basename(unquote(parsed.path)) or 'download'
                filename = path_name
            # If no extension and looks like FITS, add .fits
            if '.' not in os.path.basename(filename).split('/')[-1]:
                if ('fits' in (media_type or '').lower()) or ('fits' in url.lower()):
                    filename = filename + '.fits'
            headers['Content-Disposition'] = f'attachment; filename="{filename}"'
        except Exception:
            pass

        return StreamingResponse(response.iter_content(chunk_size=4096), media_type=media_type, headers=headers)

    except requests.exceptions.HTTPError as e:
        logger.error(f"Proxy Download HTTP Error for {url}: {e.response.status_code}")
        raise HTTPException(status_code=e.response.status_code, detail=f"Failed to download from external URL. The server responded with status {e.response.status_code}.")
    except requests.exceptions.RequestException as e:
        logger.error(f"Proxy Download RequestException for {url}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to download from external URL due to a network error: {e}")
    except Exception as e:
        logger.error(f"An unexpected error occurred in the proxy download for {url}: {e}")
        raise HTTPException(status_code=500, detail="An internal error occurred in the proxy download service.")


# --- Uploads Auto Clean Worker ---
_CLEANER_LAST_RUN_TS: float | None = None
_CLEANER_LAST_SLEEP_SEC: float | None = None
_CLEANER_LAST_PATH: str | None = None

def _neloura_quiet() -> bool:
    return str(os.getenv("NELOURA_QUIET", "")).strip().lower() in {"1", "true", "yes", "on"}


def _neloura_print(message: str) -> None:
    if not _neloura_quiet():
        print(message)


def _resolve_uploads_dir() -> Path:
    base_dir = Path.cwd().resolve()
    return (base_dir / UPLOADS_DIRECTORY).resolve() if not Path(UPLOADS_DIRECTORY).is_absolute() else Path(UPLOADS_DIRECTORY)

def _clean_uploads_dir_once() -> dict:
    global _CLEANER_LAST_RUN_TS, _CLEANER_LAST_PATH
    upload_dirs = [_resolve_uploads_dir(), (Path(FILES_DIRECTORY) / "regions").resolve()]
    cleaned = 0
    errors = 0
    for uploads_dir in upload_dirs:
        if uploads_dir.exists() and uploads_dir.is_dir():
            for p in uploads_dir.iterdir():
                try:
                    if p.is_file() or p.is_symlink():
                        p.unlink()
                    elif p.is_dir():
                        shutil.rmtree(p)
                    cleaned += 1
                except Exception:
                    errors += 1
                    continue
    _CLEANER_LAST_RUN_TS = time.time()
    _CLEANER_LAST_PATH = ", ".join(str(path) for path in upload_dirs)
    return {"path": _CLEANER_LAST_PATH, "cleaned": cleaned, "errors": errors}

async def uploads_auto_clean_worker():
    """Periodically cleans files in UPLOADS_DIRECTORY if enabled by settings."""
    try:
        first_cycle = True
        while True:
            try:
                # Use module-level constants (do not override from profiles)
                current_enable = bool(UPLOADS_AUTO_CLEAN_ENABLE)
                current_minutes = float(UPLOADS_AUTO_CLEAN_INTERVAL_MINUTES)

                # Compute sleep period first (supports fractional minutes); min 1 second
                period_sec = float(current_minutes) * 60.0
                sleep_for = period_sec

                # Do not erase active temporary cutouts every time the development
                # server restarts; the configured interval should elapse first.
                if first_cycle:
                    first_cycle = False
                    _neloura_print(f"[uploads_auto_clean] initial sleep for {sleep_for:.1f}s (enable={current_enable})")
                    await asyncio.sleep(sleep_for)
                    continue

                # Perform clean if enabled
                if current_enable:
                    outcome = _clean_uploads_dir_once()
                    _neloura_print(f"[uploads_auto_clean] cleaned: {outcome['path']} (removed={outcome['cleaned']}, errors={outcome['errors']})")
                # Debug log each cycle
                try:
                    _neloura_print(f"[uploads_auto_clean] sleeping for {sleep_for:.1f}s (enable={current_enable})")
                    global _CLEANER_LAST_SLEEP_SEC
                    _CLEANER_LAST_SLEEP_SEC = sleep_for
                except Exception:
                    pass
                await asyncio.sleep(sleep_for)
            except asyncio.CancelledError:
                break
            except Exception as e:
                _neloura_print(f"[uploads_auto_clean] error: {e}")
                # Backoff a bit on error to avoid tight loops
                await asyncio.sleep(60)
    except Exception as outer_e:
        _neloura_print(f"[uploads_auto_clean] worker exited: {outer_e}")

# Enhanced proxy endpoint for NED requests
@app.get("/ned-proxy/")
async def ned_proxy(url: str):
    """
    Enhanced proxy endpoint for accessing NED data.
    Handles different response formats and special requirements for NED.
    """
    try:
        print(f"Proxying NED request: {url}")
        
        # Create custom headers that mimic a browser
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.114 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1"
        }
        
        # Create a custom SSL context that's optimized for astronomy services
        ssl_context = ssl.create_default_context(cafile=certifi.where())
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE  # Disables certificate verification
        
        # Use aiohttp to make the request
        conn = aiohttp.TCPConnector(ssl=ssl_context)
        async with aiohttp.ClientSession(connector=conn) as session:
            async with session.get(url, headers=headers, allow_redirects=True) as response:
                if not response.ok:
                    return JSONResponse(
                        status_code=response.status,
                        content={"error": f"NED request failed: HTTP {response.status}"}
                    )
                
                # Determine the content type
                content_type = response.headers.get("Content-Type", "text/html")
                
                # Check the response content type to determine how to process it
                if "image" in content_type or "fits" in content_type.lower():
                    # For FITS files and images, return as binary data
                    content = await response.read()
                    # Provide Content-Disposition with .fits when missing
                    try:
                        parsed = urlparse(url)
                        path_name = os.path.basename(unquote(parsed.path)) or 'download'
                        filename = path_name
                        if '.' not in os.path.basename(filename).split('/')[-1]:
                            filename = filename + '.fits'
                        return Response(content=content, media_type=content_type, headers={
                            'Content-Disposition': f'attachment; filename="{filename}"'
                        })
                    except Exception:
                        return Response(content=content, media_type=content_type)
                elif "xml" in content_type:
                    # For XML responses (like object searches)
                    content = await response.text()
                    return Response(
                        content=content,
                        media_type=content_type
                    )
                elif "text/html" in content_type:
                    # For HTML responses (like image lists)
                    content = await response.text()
                    return Response(
                        content=content,
                        media_type=content_type
                    )
                else:
                    # For all other content types
                    content = await response.read()
                    return Response(
                        content=content,
                        media_type=content_type
                    )
    
    except Exception as e:
        print(f"Error in NED proxy: {e}")
        import traceback
        print(traceback.format_exc())
        return JSONResponse(
            status_code=500,
            content={"error": f"NED proxy error: {str(e)}"}
        )


# ================================
# MAST helper endpoints
# ================================

@app.get("/mast/resolve")
async def mast_resolve(name: str):
    """Deprecated: Use /mast/search with objectname instead. """
    raise HTTPException(status_code=410, detail="/mast/resolve is deprecated; call /mast/search with objectname and radius")


@app.get("/mast/search")
async def mast_search(
    ra: float = Query(None),
    dec: float = Query(None),
    objectname: str | None = Query(None, description="Optional target name to resolve via astroquery"),
    radius: float = Query(0.05, description="Search radius in degrees"),
    pagesize: int = Query(10, ge=1, le=2000, description="Page size for results"),
    page: int = Query(1, ge=1),
    mission: str | None = Query(None, description="Optional mission filter; defaults to JWST"),
    min_calib_level: int = Query(2, ge=0, description="Minimum calibration level"),
    dp_types: str = Query("image,cube", description="Comma-separated dataproduct types to include")
):
    """Search MAST CAOM observations using astroquery only (no direct MAST API)."""
    try:
        if not _ASTROQUERY_AVAILABLE:
            return JSONResponse(status_code=500, content={"error": "astroquery not available"})
        # Normalize mission (empty string means all missions; UI can choose defaults)
        mission_norm = (mission or '').strip().upper()

        # If objectname provided, prefer that and ignore ra/dec; clamp radius by mission to avoid heavy queries
        if objectname and isinstance(objectname, str):
            eff_radius = radius
            if mission_norm == 'JWST':
                eff_radius = min(radius, 0.1)
            elif mission_norm == 'HST':
                eff_radius = min(radius, 0.05)
            else:
                eff_radius = min(radius, 0.2)
            coords_arg = {'objectname': objectname.strip(), 'radius': f"{eff_radius} deg"}
        else:
            # Require coordinates
            if ra is None or dec is None:
                return JSONResponse(status_code=400, content={"error": "Either objectname or (ra, dec) must be provided"})
            eff_radius = radius
            if mission_norm == 'JWST':
                eff_radius = min(radius, 0.1)
            elif mission_norm == 'HST':
                eff_radius = min(radius, 0.05)
            else:
                eff_radius = min(radius, 0.2)
            coords_arg = {'coordinates': f"{ra} {dec}", 'radius': f"{eff_radius} deg"}

        # Limit rows server-side for faster responses
        fetch_limit = max(int(pagesize) * int(page), 1)
        try:
            Observations.ROW_LIMIT = fetch_limit  # type: ignore[attr-defined]
        except Exception:
            pass
        try:
            Observations.TIMEOUT = 20  # type: ignore[attr-defined]
        except Exception:
            pass

        # Cache wrapper to avoid repeated remote calls for same key
        @lru_cache(maxsize=256)
        def _astroquery_search_cached(key: tuple) -> list[dict]:
            coords_key, rad_k, limit_k, mission_k, min_cl_k, dpt_k = key
            dp_list_local = [s.strip().lower() for s in (dpt_k or '').split(',') if s.strip()]
            criteria_local: dict[str, object] = {
                'intentType': 'science',
            }
            # Inject either coordinates or objectname path
            if isinstance(coords_key, tuple) and coords_key and coords_key[0] == 'obj':
                criteria_local['objectname'] = coords_key[1]
                criteria_local['radius'] = f"{rad_k} deg"
            else:
                criteria_local['coordinates'] = coords_key
                criteria_local['radius'] = f"{rad_k} deg"
            if dp_list_local:
                criteria_local['dataproduct_type'] = dp_list_local
            try:
                min_cl_int = int(min_cl_k)
                if min_cl_int > 0:
                    # Exact level filter for any selected level (1..4)
                    criteria_local['calib_level'] = [min_cl_int]
            except Exception:
                pass
            if mission_k:
                criteria_local['obs_collection'] = [mission_k]
            # Single call only (no extra count or fallback queries)
            table_local = Observations.query_criteria(**criteria_local)

            wanted_cols_local = [
                'obsid', 'obs_collection', 'instrument_name', 'target_name',
                's_ra', 's_dec', 't_exptime', 'proposal_pi', 'calib_level', 'dataproduct_type',
                'filters', 'proposal_id'
            ]
            rows: list[dict] = []
            for r in table_local:
                row = {}
                for c in wanted_cols_local:
                    val = r[c] if c in r.colnames else None
                    if isinstance(val, float) and (np.isnan(val) or np.isinf(val)):
                        val = None
                    row[c] = val.item() if hasattr(val, 'item') else val
                rows.append(row)
            # Trim to requested limit (ROW_LIMIT should already limit, this is extra safety)
            return rows[:limit_k]

        if objectname and isinstance(objectname, str):
            coords_key = ('obj', objectname.strip())
        else:
            coords_key = f"{round(ra, 6)} {round(dec, 6)}"
        cache_key = (
            coords_key, round(radius, 4), int(fetch_limit),
            mission_norm, int(min_calib_level), (dp_types or '')
        )
        # Astroquery is blocking; run in a worker thread so the event loop stays responsive.
        all_rows = await anyio.to_thread.run_sync(lambda: _astroquery_search_cached(cache_key))
        start_idx = (int(page) - 1) * int(pagesize)
        end_idx = start_idx + int(pagesize)
        out_rows = all_rows[start_idx:end_idx]
        return JSONResponse(content={"data": out_rows})

    except Exception as e:
        return JSONResponse(status_code=502, content={"error": "MAST search error", "detail": str(e)})


@app.get("/mast/products")
async def mast_products(obsid: int = Query(..., description="Observation ID")):
    """Get product list for a MAST observation ID using astroquery only."""
    try:
        if not _ASTROQUERY_AVAILABLE:
            return JSONResponse(status_code=500, content={"error": "astroquery not available"})

        # Astroquery table retrieval + conversion can be slow and blocks; run in a worker thread.
        def _products_sync() -> list[dict]:
            # Limit products retrieval time
            try:
                Observations.TIMEOUT = 45  # type: ignore[attr-defined]
            except Exception:
                pass
            # Pass obsid as string per astroquery docs to avoid dtype issues
            products_table = Observations.get_product_list(str(obsid))
            filtered_rows: list[dict] = []
            for r in products_table:
                product_type = r.get('productType')
                data_uri = r.get('dataURI')
                calib = r.get('calib_level') or 0
                dpt = r.get('dataproduct_type')
                if product_type != 'SCIENCE':
                    continue
                try:
                    if int(calib) < 2:
                        continue
                except Exception:
                    continue
                if dpt not in ('image', 'cube'):
                    continue
                if isinstance(data_uri, str) and 'fitscut.cgi' in data_uri:
                    continue
                row = {k: (v.item() if hasattr(v, 'item') else v) for k, v in zip(products_table.colnames, r)}
                filtered_rows.append(row)
            try:
                filtered_rows.sort(key=lambda p: p.get('calib_level', 0), reverse=True)
            except Exception:
                pass
            return filtered_rows[:12]

        rows = await anyio.to_thread.run_sync(_products_sync)
        return JSONResponse(content={"data": rows})
    except Exception as e:
        return JSONResponse(status_code=502, content={"error": "MAST products error", "detail": str(e)})


@app.get("/mast/download")
async def mast_download(uri: str = Query(..., description="MAST dataURI or direct URL")):
    """Download a MAST product using astroquery for mast: URIs; otherwise proxy the URL."""
    try:
        if uri.startswith("mast:"):
            # Stream directly from MAST so the client sees progress immediately
            try:
                mast_url = f"https://mast.stsci.edu/api/v0.1/Download/file?uri={quote_plus(uri)}"
                hdrs = {
                    'User-Agent': 'Mozilla/5.0',
                    'Accept': '*/*'
                }
                upstream = await anyio.to_thread.run_sync(
                    lambda: requests.get(
                        mast_url,
                        headers=hdrs,
                        timeout=PROXY_DOWNLOAD_TIMEOUT,
                        allow_redirects=True,
                        verify=False,
                        stream=True,
                    )
                )
                upstream.raise_for_status()

                media_type = upstream.headers.get('Content-Type', 'application/octet-stream')
                headers: dict[str, str] = {}
                # Prefer upstream filename if provided
                disp = upstream.headers.get('Content-Disposition')
                if disp:
                    headers['Content-Disposition'] = disp
                else:
                    base_name = os.path.basename(uri.split('/')[-1]) or 'download.fits'
                    headers['Content-Disposition'] = f'attachment; filename="{base_name}"'
                cl = upstream.headers.get('Content-Length')
                if cl:
                    headers['Content-Length'] = cl

                return StreamingResponse(upstream.iter_content(chunk_size=4096), media_type=media_type, headers=headers)
            except requests.exceptions.HTTPError as e:
                raise HTTPException(status_code=e.response.status_code, detail=f"MAST download failed with HTTP {e.response.status_code}")
            except Exception as e:
                # Fallback to astroquery if direct stream fails and astroquery is available
                if not _ASTROQUERY_AVAILABLE:
                    raise HTTPException(status_code=502, detail=f"MAST streaming error: {e}")
                tmp_dir = tempfile.mkdtemp()
                base_name = os.path.basename(uri.split('/')[-1]) or 'download.fits'
                status, _, _ = Observations.download_file(uri, local_path=tmp_dir)
                if str(status).upper() != 'COMPLETE':
                    raise HTTPException(status_code=502, detail=f"MAST download failed: {status}")
                candidate = os.path.join(tmp_dir, base_name)
                if not os.path.exists(candidate):
                    entries = [p for p in os.listdir(tmp_dir) if os.path.isfile(os.path.join(tmp_dir, p))]
                    if not entries:
                        raise HTTPException(status_code=502, detail="MAST download error: file not found after download")
                    base_name = entries[0]
                    candidate = os.path.join(tmp_dir, base_name)
                media_type = 'application/fits' if base_name.lower().endswith(('.fits', '.fit', '.fts')) else 'application/octet-stream'
                headers = {'Content-Disposition': f'attachment; filename="{base_name}"'}
                try:
                    headers['Content-Length'] = str(os.path.getsize(candidate))
                except Exception:
                    pass
                def file_iter_and_cleanup():
                    try:
                        with open(candidate, 'rb') as f:
                            while True:
                                chunk = f.read(4096)
                                if not chunk:
                                    break
                                yield chunk
                    finally:
                        try:
                            os.remove(candidate)
                        except Exception:
                            pass
                        try:
                            os.rmdir(tmp_dir)
                        except Exception:
                            pass
                return StreamingResponse(file_iter_and_cleanup(), media_type=media_type, headers=headers)
            except Exception as e:
                raise HTTPException(status_code=502, detail=f"MAST download error: {e}")
        else:
            headers = {
                'User-Agent': 'Mozilla/5.0',
                'Accept': '*/*'
            }
            resp = requests.get(uri, headers=headers, timeout=PROXY_DOWNLOAD_TIMEOUT, allow_redirects=True, verify=False, stream=True)
            resp.raise_for_status()
            media_type = resp.headers.get('Content-Type', 'application/octet-stream')
            return StreamingResponse(resp.iter_content(chunk_size=4096), media_type=media_type)
    except HTTPException:
        raise
    except Exception as e:
        return JSONResponse(status_code=502, content={"error": "MAST download error", "detail": str(e)})


import numpy as np
import requests
from urllib.parse import quote_plus
import aiohttp
import ssl
import certifi
import re
import requests
from urllib.parse import quote_plus


# Try to use astroquery for faster and more reliable MAST mission filtering
try:
    from astroquery.mast import Observations  # type: ignore
    from astropy.coordinates import SkyCoord  # type: ignore
    import astropy.units as u  # type: ignore
    _ASTROQUERY_AVAILABLE = True
except Exception:
    _ASTROQUERY_AVAILABLE = False



import numpy as np
import io
import base64
import threading
import queue
from PIL import Image
import multiprocessing as mp
from functools import partial, lru_cache
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor
# =============================================================================
# OLD FitsTileGenerator CLASS COMPLETELY REMOVED
# =============================================================================
# The original complex FitsTileGenerator class has been completely removed
# because it was causing 'cannot pickle _thread.lock object' errors.
# It has been replaced with SimpleTileGenerator (defined at end of file).
# =============================================================================
def make_file_id(path_like, hdu_index: int | str) -> str:
    """Generate a unique file id based on absolute path + HDU index to avoid basename collisions."""
    try:
        p = str(path_like)
        try:
            p = str(Path(p).resolve())
        except Exception:
            import os as _os
            p = _os.path.abspath(p)
        # Keep backward compatibility for numeric HDU indexes, but allow composite keys (e.g. "2,17" for cube slice)
        try:
            suffix = str(int(hdu_index))
        except Exception:
            suffix = str(hdu_index)
        return f"{p}:{suffix}"
    except Exception:
        return f"{str(path_like)}:{hdu_index}"


def _current_session_slice_index(session_data: dict) -> int | None:
    try:
        v = session_data.get("current_slice_index", None)
        if v is None:
            return None
        v = int(v)
        # slice 0 is a valid cube channel; keep it (only negative means "unset")
        return v if v >= 0 else None
    except Exception:
        return None


def _make_active_file_id(fits_file: str, hdu_index: int, slice_index: int | None) -> str:
    if slice_index is None:
        return make_file_id(fits_file, hdu_index)
    # Composite id: "hdu,slice" (slice 0 included; fixes inconsistent orientation between slice 0 and others)
    return make_file_id(fits_file, f"{int(hdu_index)},{int(slice_index)}")


def _get_session_display_settings(session_data: dict) -> dict | None:
    try:
        s = session_data.get("display_settings")
        return s if isinstance(s, dict) else None
    except Exception:
        return None


def _set_session_display_settings(session_data: dict, settings: dict) -> None:
    try:
        session_data["display_settings"] = settings
    except Exception:
        pass


def _apply_display_settings_to_generator(tile_generator, settings: dict | None) -> None:
    """
    Apply persisted display settings (min/max, colormap, scaling, invert) to a generator.
    Safe no-op if settings is missing.
    """
    if not tile_generator or not isinstance(settings, dict):
        return
    try:
        if "min_value" in settings and settings["min_value"] is not None:
            tile_generator.min_value = float(settings["min_value"])
        if "max_value" in settings and settings["max_value"] is not None:
            tile_generator.max_value = float(settings["max_value"])
        if "color_map" in settings and settings["color_map"] is not None:
            resolved = resolve_color_map_key(settings["color_map"]) or 'grayscale'
            if getattr(tile_generator, "color_map", None) != resolved:
                tile_generator.color_map = resolved
                try:
                    tile_generator._update_colormap_lut()
                except Exception:
                    pass
        if "scaling_function" in settings and settings["scaling_function"] is not None:
            tile_generator.scaling_function = str(settings["scaling_function"])
        if "invert_colormap" in settings:
            tile_generator.invert_colormap = bool(settings["invert_colormap"])
        try:
            tile_generator.overview_image = None
        except Exception:
            pass
    except Exception:
        pass


def _is_colab_drive_path(path_like) -> bool:
    try:
        p = Path(path_like)
        candidates = [str(p)]
        try:
            candidates.append(str(p.resolve()))
        except Exception:
            pass
        return any(
            candidate.startswith("/content/drive/")
            or candidate.startswith("content/drive/")
            or candidate.startswith("files/content/drive/")
            for candidate in candidates
        )
    except Exception:
        return False


def _header_shape_2d(header) -> tuple[int, int]:
    width = int(header.get("NAXIS1", 0) or 0)
    height = int(header.get("NAXIS2", 0) or 0)
    return width, height


def _header_initial_display_range(header) -> tuple[float | None, float | None]:
    try:
        datamin = header.get("DATAMIN", None)
        datamax = header.get("DATAMAX", None)
        if datamin is None or datamax is None:
            return None, None
        datamin = float(datamin)
        datamax = float(datamax)
        if np.isfinite(datamin) and np.isfinite(datamax) and datamin < datamax:
            return datamin, datamax
    except Exception:
        pass
    return None, None


def _sample_display_range_from_hdu(hdu, width: int, height: int) -> tuple[float | None, float | None]:
    try:
        data = hdu.data
        if data is None:
            return None, None
        if getattr(data, "ndim", 0) > 2:
            if data.ndim == 3:
                data = data[0, :, :]
            elif data.ndim == 4:
                data = data[0, 0, :, :]
            else:
                data = data.reshape((-1, height, width))[0]

        win_size = int(os.getenv("COLAB_DRIVE_RANGE_SAMPLE_SIZE", "512"))
        win_h = max(1, min(int(height), win_size))
        win_w = max(1, min(int(width), win_size))
        y0 = max(0, int(height) // 2 - win_h // 2)
        x0 = max(0, int(width) // 2 - win_w // 2)
        sample = np.asarray(data[y0:y0 + win_h, x0:x0 + win_w])
        sample = sample[np.isfinite(sample)]
        if sample.size == 0:
            return None, None
        vmin = float(np.percentile(sample, DYNAMIC_RANGE_PERCENTILES["q_min"]))
        vmax = float(np.percentile(sample, DYNAMIC_RANGE_PERCENTILES["q_max"]))
        if np.isfinite(vmin) and np.isfinite(vmax) and vmin < vmax:
            return vmin, vmax
        vmin = float(np.min(sample))
        vmax = float(np.max(sample))
        if np.isfinite(vmin) and np.isfinite(vmax):
            if vmin == vmax:
                return vmin - 0.5, vmax + 0.5
            if vmin < vmax:
                return vmin, vmax
    except Exception:
        pass
    return None, None


def _fast_tile_info_from_header(fits_file: str, hdu_index: int, session_data: dict | None = None) -> dict:
    with fits.open(fits_file, memmap=True, lazy_load_hdus=True, do_not_scale_image_data=True) as hdul:
        if not (0 <= hdu_index < len(hdul)):
            raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")
        header = hdul[hdu_index].header
        width, height = _header_shape_2d(header)
        if width <= 0 or height <= 0:
            raise HTTPException(status_code=400, detail="Selected HDU does not expose 2D image dimensions in its header.")

        tile_size = IMAGE_TILE_SIZE_PX
        max_level = max(0, int(np.ceil(np.log2(max(width, height) / tile_size))))
        info = {
            "width": width,
            "height": height,
            "tileSize": tile_size,
            "maxLevel": max_level,
            "minLevel": 0,
            "bunit": header.get("BUNIT", None),
            "color_map": "grayscale",
            "scaling_function": "linear",
            "invert_colormap": False,
        }

        settings = _get_session_display_settings(session_data or {})
        if isinstance(settings, dict):
            if settings.get("color_map") is not None:
                info["color_map"] = resolve_color_map_key(settings.get("color_map")) or "grayscale"
            if settings.get("scaling_function") is not None:
                info["scaling_function"] = str(settings.get("scaling_function"))
            if "invert_colormap" in settings:
                info["invert_colormap"] = bool(settings.get("invert_colormap"))
            if settings.get("min_value") is not None and settings.get("max_value") is not None:
                try:
                    info["initial_display_min"] = float(settings.get("min_value"))
                    info["initial_display_max"] = float(settings.get("max_value"))
                except Exception:
                    pass

        if "initial_display_min" not in info or "initial_display_max" not in info:
            datamin, datamax = _header_initial_display_range(header)
            if datamin is not None and datamax is not None:
                info["initial_display_min"] = datamin
                info["initial_display_max"] = datamax
            else:
                sample_min, sample_max = _sample_display_range_from_hdu(hdul[hdu_index], width, height)
                if sample_min is not None and sample_max is not None:
                    info["initial_display_min"] = sample_min
                    info["initial_display_max"] = sample_max

        try:
            info["flip_y"] = _display_flip_y_for_open_hdu(hdul, hdu_index)
        except Exception:
            info["flip_y"] = False

        return info


@app.post("/request-tiles/")
async def request_tiles(request: Request):
    """Request prefetching of tiles for a specific region (session-scoped)."""
    session = getattr(request.state, "session", None)
    if session is None:
        return JSONResponse(status_code=401, content={"error": "Missing session"})
    session_data = session.data

    try:
        data = await request.json()
        level = data.get("level")
        center_x = data.get("centerX")
        center_y = data.get("centerY")
        radius = data.get("radius", 2)
        
        if level is None or center_x is None or center_y is None:
            return JSONResponse(status_code=400, content={"error": "Missing required parameters"})
        
        fits_file = session_data.get("current_fits_file")
        if not fits_file:
            return JSONResponse(status_code=400, content={"error": "No FITS file currently loaded"})

        hdu_index = int(session_data.get("current_hdu_index", 0))
        slice_index = _current_session_slice_index(session_data)
        file_id = _make_active_file_id(fits_file, hdu_index, slice_index)

        session_generators = session_data.setdefault("active_tile_generators", {})
        tile_generator = session_generators.get(file_id)
        if tile_generator is None:
            return JSONResponse(status_code=400, content={"error": "Tile generator not initialized for this session"})

        tile_generator.request_tiles(level, center_x, center_y, radius)
        return JSONResponse(content={"status": "success"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Failed to request tiles: {str(e)}"})
@app.get("/fits-tile-info/")
async def get_fits_tile_information(request: Request):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    fits_file = session_data.get("current_fits_file")
    hdu_index = int(session_data.get("current_hdu_index", 0))

    if not fits_file:
        raise HTTPException(status_code=400, detail="No FITS file currently loaded.")

    slice_index = _current_session_slice_index(session_data)
    file_id = _make_active_file_id(fits_file, hdu_index, slice_index)
    session_generators = session_data.setdefault("active_tile_generators", {})
    tile_generator = session_generators.get(file_id)

    if _is_colab_drive_path(fits_file) and not tile_generator:
        try:
            info = _fast_tile_info_from_header(fits_file, hdu_index, session_data)
            if session is not None and getattr(session, "session_id", None):
                info["session_id"] = session.session_id
            return JSONResponse(content=info)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to read fast tile info: {str(e)}")

    if not tile_generator:
        try:
            # Initialize generator using the shared executor
            loop = asyncio.get_running_loop()
            tile_generator = await loop.run_in_executor(app.state.thread_executor, SimpleTileGenerator, fits_file, hdu_index)
            # IMPORTANT: apply session display settings so zoomed-in tiles match the current min/max/colormap.
            try:
                _apply_display_settings_to_generator(tile_generator, _get_session_display_settings(session_data))
            except Exception:
                pass
            session_generators[file_id] = tile_generator
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to initialize tile generator: {str(e)}")

    # Always return tile info (even if generator already existed)
    try:
        if _is_colab_drive_path(fits_file):
            info = tile_generator.get_minimal_tile_info()
        else:
            info = tile_generator.get_tile_info()
        # Expose flip_y to frontend for WCS/overlay correctness
        try:
            info["flip_y"] = bool(getattr(tile_generator, "_flip_required", False))
        except Exception:
            info["flip_y"] = False
        # Ensure fields the frontend expects
        if "minLevel" not in info:
            info["minLevel"] = 0
        # Fire-and-forget overview generation in background
        try:
            if (not _is_colab_drive_path(fits_file)) and not getattr(tile_generator, "overview_generated", False):
                loop = asyncio.get_running_loop()
                asyncio.create_task(loop.run_in_executor(app.state.thread_executor, tile_generator.ensure_overview_generated))
        except Exception:
            pass
        # If overview already available, include it
        if getattr(tile_generator, "overview_image", None):
            info["overview"] = tile_generator.overview_image
        # Surface effective session id so frontend can persist it and authorize
        # subsequent tile XHR requests.
        try:
            if session is not None and getattr(session, "session_id", None):
                info["session_id"] = session.session_id
        except Exception:
            pass
        return JSONResponse(content=info)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get tile info: {str(e)}")
@app.get("/fits-tile/{level}/{x}/{y}")
async def get_fits_tile(level: int, x: int, y: int, request: Request):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    try:
        fits_file = session_data.get("current_fits_file")
        hdu_index = int(session_data.get("current_hdu_index", 0))
        if not fits_file:
            return JSONResponse(status_code=400, content={"error": "No FITS file currently loaded in session"})

        slice_index = _current_session_slice_index(session_data)
        file_id = _make_active_file_id(fits_file, hdu_index, slice_index)
        session_generators = session_data.setdefault("active_tile_generators", {})
        tile_generator = session_generators.get(file_id)
        if not tile_generator:
            # Single-flight generator creation: a burst of parallel tile requests for
            # the same file must not each build a generator and read the whole file
            # (critical on slow Colab Drive/FUSE storage).
            gen_locks = session_data.setdefault("_tile_generator_locks", {})
            gen_lock = gen_locks.get(file_id)
            if gen_lock is None:
                gen_lock = asyncio.Lock()
                gen_locks[file_id] = gen_lock
            async with gen_lock:
                tile_generator = session_generators.get(file_id)
                if not tile_generator:
                    if not Path(fits_file).exists():
                        return JSONResponse(status_code=404, content={"error": f"FITS file path not found: {fits_file}"})
                    # Initialize generator and dynamic range using shared executor
                    loop = asyncio.get_running_loop()
                    tile_generator = await loop.run_in_executor(app.state.thread_executor, SimpleTileGenerator, fits_file, hdu_index)
                    await loop.run_in_executor(app.state.thread_executor, tile_generator.ensure_dynamic_range_calculated)
                    # IMPORTANT: apply session display settings so zoomed-in tiles match the current min/max/colormap.
                    try:
                        _apply_display_settings_to_generator(tile_generator, _get_session_display_settings(session_data))
                    except Exception:
                        pass
                    session_generators[file_id] = tile_generator

        # Per-session tile cache
        session_tile_cache = session_data.setdefault("tile_cache", TileCache(max_size=TILE_CACHE_MAX_SIZE))

        invert_flag = int(getattr(tile_generator, "invert_colormap", False))
        tile_key = (
            f"{file_id}/{level}/{x}/{y}/"
            f"{tile_generator.color_map}/{tile_generator.scaling_function}/"
            f"{tile_generator.min_value}/{tile_generator.max_value}/{invert_flag}"
        )
        no_store_headers = {
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
        }

        cached_tile = session_tile_cache.get(tile_key)
        if cached_tile:
            return Response(content=cached_tile, media_type="image/png", headers=no_store_headers)

        # Generate tile in a worker thread (PNG encoding can be heavy), limited by semaphore
        render_sem = getattr(app.state, "tile_render_semaphore", None)
        if render_sem is None:
            render_sem = asyncio.Semaphore(3)
            app.state.tile_render_semaphore = render_sem
        async with render_sem:
            loop = asyncio.get_running_loop()
            tile_data = await loop.run_in_executor(app.state.thread_executor, tile_generator.get_tile, level, x, y)
        if tile_data is None:
            return JSONResponse(status_code=404, content={"error": f"Tile ({level},{x},{y}) data not found or generation failed"})

        session_tile_cache.put(tile_key, tile_data)
        return Response(content=tile_data, media_type="image/png", headers=no_store_headers)
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Failed to get tile: {str(e)}"})


def _resolve_browser_fits_path(filepath: str) -> Path:
    raw = str(filepath or "").replace("\\", "/").lstrip("/")
    if not raw or "\x00" in raw or ".." in Path(raw).parts:
        raise HTTPException(status_code=400, detail="Invalid FITS filepath")
    path = Path(FILES_DIRECTORY) / raw
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"File not found: {filepath}")
    return path


class FitsConvolutionRequest(BaseModel):
    filepath: str
    hdu: int = 0
    input_beam_arcsec: float
    target_beam_arcsec: float


@app.get("/fits-beam/")
async def get_fits_beam(
    request: Request,
    filepath: str = Query(...),
    hdu: int = Query(0, ge=0),
):
    """Return the circularized restoring beam and its original major/minor values."""
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    path = _resolve_browser_fits_path(filepath)
    with fits.open(path, memmap=True, lazy_load_hdus=True, do_not_scale_image_data=True) as hdul:
        if hdu >= len(hdul):
            raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu}")
        header = hdul[hdu].header

        def _beam_arcsec(key: str):
            try:
                value = float(header.get(key))
                return value * 3600.0 if np.isfinite(value) and value > 0 else None
            except (TypeError, ValueError):
                return None

        major = _beam_arcsec("BMAJ")
        minor = _beam_arcsec("BMIN")
        values = [value for value in (major, minor) if value is not None]
        return {
            "available": bool(values),
            "input_beam_arcsec": max(values) if values else None,
            "beam_major_arcsec": major,
            "beam_minor_arcsec": minor,
            "beam_pa_degrees": header.get("BPA"),
        }


@app.post("/convolve-fits/")
async def convolve_fits(request: Request, payload: FitsConvolutionRequest):
    """Convolve a temporary FITS image from its current circular beam to a larger target beam."""
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")

    input_beam = float(payload.input_beam_arcsec)
    target_beam = float(payload.target_beam_arcsec)
    if not np.isfinite(input_beam) or input_beam <= 0:
        raise HTTPException(status_code=400, detail="Input beam must be greater than zero")
    if not np.isfinite(target_beam) or target_beam <= input_beam:
        raise HTTPException(status_code=400, detail="Target beam must be larger than the input beam")

    path = _resolve_browser_fits_path(payload.filepath)
    with fits.open(path, memmap=True, lazy_load_hdus=True) as hdul:
        if payload.hdu < 0 or payload.hdu >= len(hdul):
            raise HTTPException(status_code=400, detail=f"Invalid HDU index: {payload.hdu}")
        source_hdu = hdul[payload.hdu]
        if source_hdu.data is None:
            raise HTTPException(status_code=400, detail="Selected HDU has no image data")
        data = np.squeeze(np.asarray(source_hdu.data, dtype=np.float32))
        if data.ndim != 2:
            raise HTTPException(status_code=400, detail="Convolution requires a 2D FITS image")
        header = source_hdu.header.copy()

    try:
        celestial_wcs = WCS(header).celestial
        scale_x, scale_y = _compute_arcsec_per_pixel_xy(celestial_wcs)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Unable to determine FITS pixel scale: {exc}") from exc

    kernel_fwhm = math.sqrt(max(0.0, target_beam * target_beam - input_beam * input_beam))
    sigma_x = kernel_fwhm / (2.0 * math.sqrt(2.0 * math.log(2.0)) * scale_x)
    sigma_y = kernel_fwhm / (2.0 * math.sqrt(2.0 * math.log(2.0)) * scale_y)
    if not np.isfinite(sigma_x) or not np.isfinite(sigma_y):
        raise HTTPException(status_code=400, detail="Calculated convolution kernel is invalid")

    from astropy.convolution import Gaussian2DKernel, convolve_fft
    kernel = Gaussian2DKernel(
        x_stddev=sigma_x,
        y_stddev=sigma_y,
        mode="oversample",
        factor=5,
    )
    result = convolve_fft(
        data,
        kernel,
        boundary="fill",
        fill_value=0.0,
        nan_treatment="interpolate",
        normalize_kernel=True,
        preserve_nan=True,
        allow_huge=True,
    ).astype(np.float32, copy=False)

    header["BMAJ"] = target_beam / 3600.0
    header["BMIN"] = target_beam / 3600.0
    header["BPA"] = 0.0
    header.add_history(
        f"Convolved by Neloura from {input_beam:.8g} arcsec to {target_beam:.8g} arcsec circular beam"
    )

    uploads_dir = _resolve_uploads_dir()
    uploads_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{path.stem}_convolved_{target_beam:.4g}arcsec_{int(time.time())}.fits"
    filename = _safe_filename_component(filename, f"convolved_{int(time.time())}.fits")
    if not filename.lower().endswith(".fits"):
        filename += ".fits"
    output_path = uploads_dir / filename
    fits.PrimaryHDU(data=result, header=header).writeto(output_path, overwrite=True)
    return {
        "success": True,
        "filename": filename,
        "filepath": f"uploads/{filename}",
        "input_beam_arcsec": input_beam,
        "target_beam_arcsec": target_beam,
        "kernel_fwhm_arcsec": kernel_fwhm,
    }


def _pick_first_image_hdu(path: Path, requested_hdu=None) -> int:
    with fits.open(str(path), ignore_missing_end=True, memmap=True, lazy_load_hdus=True, do_not_scale_image_data=True) as hdul:
        def _is_image_header(hdu) -> bool:
            try:
                header = hdu.header
                naxis = int(header.get("NAXIS", 0) or 0)
                width = int(header.get("NAXIS1", 0) or 0)
                height = int(header.get("NAXIS2", 0) or 0)
                return naxis >= 2 and width > 0 and height > 0
            except Exception:
                return False

        if requested_hdu is not None:
            hdu_index = int(requested_hdu)
            if hdu_index < 0 or hdu_index >= len(hdul):
                raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")
            if not _is_image_header(hdul[hdu_index]):
                raise HTTPException(status_code=400, detail=f"HDU {hdu_index} is not an image HDU.")
            return hdu_index
        for idx, hdu in enumerate(hdul):
            if _is_image_header(hdu):
                return idx
    raise HTTPException(status_code=400, detail="No image HDU found in FITS file.")


def _get_rgb_generator(session_data: dict, create: bool = False) -> RGBTileGenerator | None:
    rgb_generator = session_data.get("rgb_tile_generator")
    if rgb_generator is None and create:
        rgb_generator = RGBTileGenerator()
        session_data["rgb_tile_generator"] = rgb_generator
    return rgb_generator


def _rgb_tile_info_with_session(rgb_generator: RGBTileGenerator, session: SessionContext) -> dict:
    info = rgb_generator.get_tile_info()
    try:
        if session is not None and getattr(session, "session_id", None):
            info["session_id"] = session.session_id
    except Exception:
        pass
    return info


@app.post("/rgb/set-channel/")
async def rgb_set_channel(request: Request):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data
    data = await request.json()

    channel = str(data.get("channel", "")).lower()
    filepath = data.get("filepath")
    hdu_index = _pick_first_image_hdu(_resolve_browser_fits_path(filepath), data.get("hdu"))
    path = _resolve_browser_fits_path(filepath)

    loop = asyncio.get_running_loop()
    generator = await loop.run_in_executor(app.state.thread_executor, SimpleTileGenerator, str(path), hdu_index)
    try:
        flip_y, _, _ = analyze_wcs_orientation(generator.header, None)
        if flip_y:
            setattr(generator, "_flip_required", True)
    except Exception:
        pass
    try:
        settings = {
            "color_map": data.get("color_map"),
            "scaling_function": data.get("scaling_function"),
            "invert_colormap": data.get("invert_colormap"),
        }
        if data.get("min_value") is not None:
            settings["min_value"] = data.get("min_value")
        if data.get("max_value") is not None:
            settings["max_value"] = data.get("max_value")
        _apply_display_settings_to_generator(generator, settings)
    except Exception:
        pass

    rgb_generator = _get_rgb_generator(session_data, create=True)
    started_new_rgb = False
    try:
        rgb_generator.set_channel(channel, generator, str(filepath), hdu_index)
    except ValueError as exc:
        msg = str(exc)
        if msg.startswith(RGBTileGenerator.WCS_MISMATCH_PREFIX):
            try:
                generator.cleanup()
            except Exception:
                pass
            detail = msg[len(RGBTileGenerator.WCS_MISMATCH_PREFIX):].strip() or msg
            raise HTTPException(status_code=400, detail=detail)
        if data.get("replace_incompatible"):
            try:
                rgb_generator.clear_except(channel)
                rgb_generator.set_channel(channel, generator, str(filepath), hdu_index)
                started_new_rgb = True
            except ValueError:
                try:
                    generator.cleanup()
                except Exception:
                    pass
                raise HTTPException(status_code=400, detail=msg)
        else:
            try:
                generator.cleanup()
            except Exception:
                pass
            raise HTTPException(status_code=400, detail=msg)

    if started_new_rgb:
        try:
            rgb_generator.channel_meta[channel]["started_new_rgb"] = True
        except Exception:
            pass

    # Region cutouts use the session file as the on-screen reference. RGB replaces
    # that view, so keep the reference pointed at the base channel.
    try:
        base_name = rgb_generator._base_channel()
        base_meta = rgb_generator.channel_meta.get(base_name) or {}
        base_path = base_meta.get("filepath")
        if base_path:
            session_data["current_fits_file"] = str(_resolve_browser_fits_path(base_path))
            session_data["current_hdu_index"] = int(base_meta.get("hdu") or 0)
    except Exception:
        pass

    # Pre-warm local files only. On Colab Drive this competes with tile/histogram
    # requests and can make startup much slower.
    if not _is_colab_drive_path(path):
        def _prewarm(gen):
            try:
                gen._ensure_image_data_loaded()
                gen.ensure_dynamic_range_calculated()
            except Exception:
                pass
        threading.Thread(target=_prewarm, args=(generator,), daemon=True).start()

    return JSONResponse(content=_rgb_tile_info_with_session(rgb_generator, session))


@app.get("/rgb/set-channel/")
async def rgb_set_channel_get_hint():
    raise HTTPException(status_code=405, detail="/rgb/set-channel/ is a POST API used by the RGB UI. Open the Neloura app instead of this URL directly.")

@app.post("/rgb/clear/")
async def rgb_clear(request: Request):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    rgb_generator = _get_rgb_generator(session.data, create=False)
    if rgb_generator is not None:
        rgb_generator.cleanup()
        session.data.pop("rgb_tile_generator", None)
    return JSONResponse(content={"status": "success"})


@app.post("/rgb/update-channel/")
async def rgb_update_channel(request: Request):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data
    data = await request.json()
    rgb_generator = _get_rgb_generator(session_data, create=False)
    if rgb_generator is None:
        raise HTTPException(status_code=404, detail="RGB image is not initialized")
    try:
        rgb_generator.update_channel(data.get("channel"), data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(content=_rgb_tile_info_with_session(rgb_generator, session))


@app.post("/rgb/channel-histogram/")
async def rgb_channel_histogram(request: Request):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    data = await request.json()
    rgb_generator = _get_rgb_generator(session.data, create=False)
    if rgb_generator is None:
        raise HTTPException(status_code=404, detail="RGB image is not initialized")
    try:
        hist = rgb_generator.channel_histogram(
            data.get("channel"),
            bins=int(data.get("bins", 256)),
            min_val=data.get("min_val"),
            max_val=data.get("max_val"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse(content=hist)


@app.get("/rgb/channel-histogram/")
async def rgb_channel_histogram_get_hint():
    raise HTTPException(status_code=405, detail="/rgb/channel-histogram/ is a POST API used by the RGB UI. Open the Neloura app instead of this URL directly.")


@app.post("/rgb/channel-percentile/")
async def rgb_channel_percentile(request: Request):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    data = await request.json()
    channel = str(data.get("channel", "")).lower()
    q = float(data.get("percentile", 0.99))
    if q <= 0 or q > 1:
        raise HTTPException(status_code=400, detail="Percentile must be in the range (0, 1].")
    rgb_generator = _get_rgb_generator(session.data, create=False)
    if rgb_generator is None or channel not in rgb_generator.channels or rgb_generator.channels.get(channel) is None:
        raise HTTPException(status_code=404, detail="RGB channel is not loaded")
    gen = rgb_generator.channels[channel]
    data_arr = rgb_generator._channel_sample_for_stats(gen)
    if data_arr is None or data_arr.size == 0:
        raise HTTPException(status_code=400, detail="Channel image has no pixels")
    sample = data_arr[np.isfinite(data_arr)]
    if sample.size == 0:
        raise HTTPException(status_code=400, detail="Channel image has no finite pixels")
    min_value = float(np.min(sample))
    max_value = float(np.percentile(sample, q * 100.0))
    if not np.isfinite(min_value) or not np.isfinite(max_value) or max_value <= min_value:
        max_value = float(np.max(sample))
    return JSONResponse(content={"min_value": min_value, "max_value": max_value})


@app.get("/rgb/tile-info/")
async def rgb_tile_info(request: Request):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    rgb_generator = _get_rgb_generator(session.data, create=False)
    if rgb_generator is None:
        raise HTTPException(status_code=404, detail="RGB image is not initialized")
    try:
        return JSONResponse(content=_rgb_tile_info_with_session(rgb_generator, session))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/rgb-tile/{level}/{x}/{y}")
async def rgb_tile(level: int, x: int, y: int, request: Request):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data
    rgb_generator = _get_rgb_generator(session_data, create=False)
    if rgb_generator is None:
        raise HTTPException(status_code=404, detail="RGB image is not initialized")

    no_store_headers = {
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache",
    }
    render_sem = getattr(app.state, "tile_render_semaphore", None)
    if render_sem is None:
        render_sem = asyncio.Semaphore(3)
        app.state.tile_render_semaphore = render_sem
    try:
        async with render_sem:
            loop = asyncio.get_running_loop()
            tile_data = await loop.run_in_executor(app.state.thread_executor, rgb_generator.get_tile, level, x, y)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if tile_data is None:
        raise HTTPException(status_code=404, detail="RGB tile unavailable")
    return Response(content=tile_data, media_type="image/png", headers=no_store_headers)

# Add this new endpoint to list available files in the "files" directory
@app.get("/list-files-for-frontend/")
@app.get("/list-files-for-frontend/{path:path}")
async def list_files_for_frontend(path: str = "", search: str = Query(None)):
    """List available FITS files and directories in the specified path.
    
    Args:
        path: Relative path within the files directory (optional)
        search: Search term to filter files and folders (optional)
    """
    try:
        # Base directory is "files"
        base_dir = Path(FILES_DIRECTORY)
        
        # Construct the full directory path
        current_dir = base_dir / path if path else base_dir
        
        # Ensure the path exists and is within the files directory
        if not current_dir.exists():
            return JSONResponse(
                status_code=404,
                content={"error": f"Path '{path}' not found"}
            )
        
        # Security check: ensure the path is within the files directory
        if ".." in Path(path).parts:
            return JSONResponse(
                status_code=403,
                content={"error": "Access denied: directory traversal not allowed"}
            )
        
        items = []

        if search and str(search).strip():
            # Recursive, case-insensitive search (matches name/path regardless of upper/lower case)
            needle = str(search).strip().casefold()
            stack = [current_dir]
            seen_dirs = set()
            while stack:
                scan_dir = stack.pop()
                try:
                    stat = scan_dir.stat()
                    dir_key = (getattr(stat, "st_dev", None), getattr(stat, "st_ino", None))
                    if dir_key in seen_dirs:
                        continue
                    seen_dirs.add(dir_key)
                except Exception:
                    pass

                try:
                    children = list(scan_dir.iterdir())
                except Exception:
                    continue

                for entry in children:
                    try:
                        rel_path = str(entry.relative_to(base_dir))
                        rel_parts = Path(rel_path).parts
                        if any(part.startswith('.') for part in rel_parts):
                            continue
                    except Exception:
                        continue

                    try:
                        is_dir = entry.is_dir()
                    except Exception:
                        is_dir = False
                    if is_dir:
                        stack.append(entry)

                    # Match is intentionally against the *name* only (not full path),
                    # so searching "3627" won't return unrelated files that just live
                    # under a directory named "...3627...".
                    hay = f"{entry.name}".casefold()
                    if needle not in hay:
                        continue

                    if is_dir:
                        items.append({
                            "name": entry.name,
                            "path": rel_path,
                            "type": "directory",
                            "modified": entry.stat().st_mtime
                        })
                    elif entry.is_file() and entry.suffix.lower() in ['.fits', '.fit']:
                        items.append({
                            "name": entry.name,
                            "path": rel_path,
                            "type": "file",
                            "size": entry.stat().st_size,
                            "modified": entry.stat().st_mtime
                        })
        else:
            # Original behavior: list contents of the current directory
            # Add directories first
            for dir_path in current_dir.glob("*/"):
                if dir_path.is_dir():
                    rel_path = str(dir_path.relative_to(base_dir))
                    items.append({
                        "name": dir_path.name,
                        "path": rel_path,
                        "type": "directory",
                        "modified": dir_path.stat().st_mtime
                    })
            
            # Add FITS files (with case-insensitive extension matching)
            for extension in ["*.fits", "*.fit", "*.FITS", "*.FIT"]:
                for file_path in current_dir.glob(extension):
                    if file_path.is_file():
                        rel_path = str(file_path.relative_to(base_dir))
                        items.append({
                            "name": file_path.name,
                            "path": rel_path,
                            "type": "file",
                            "size": file_path.stat().st_size,
                            "modified": file_path.stat().st_mtime
                        })

        # Sort items: directories first, then files, both alphabetically
        items.sort(key=lambda x: (x["type"] != "directory", x["name"].lower()))
        
        return JSONResponse(content={
            "current_path": path,
            "items": items
        })
        
    except Exception as e:
        print(f"Error listing files: {str(e)}")
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to list files: {str(e)}"}
        )
# Add endpoint to



def table_to_serializable(table: Table) -> list:
    """Converts an Astropy Table to a list of dictionaries."""
    sources_list = []
    for row in table:
        source_dict = {}
        for col_name in table.colnames:
            val = row[col_name]
            if isinstance(val, (np.integer, np.floating)):
                if np.isnan(val) or np.isinf(val):
                    source_dict[col_name] = None
                else:
                    source_dict[col_name] = val.item()
            elif isinstance(val, bytes):
                source_dict[col_name] = val.decode('utf-8', errors='ignore')
            elif isinstance(val, str) or isinstance(val, (int, float, bool)) or val is None:
                if isinstance(val, float) and (np.isnan(val) or np.isinf(val)):
                    source_dict[col_name] = None
                else:
                    source_dict[col_name] = val
            else:
                source_dict[col_name] = str(val)
        sources_list.append(source_dict)
    return sources_list
@app.get("/cone-search/")
async def cone_search(ra: float, dec: float, radius: float, catalog_name: str):
    """
    Performs a cone search in a given catalog.
    """
    catalogs_dir = Path(CATALOGS_DIRECTORY)  # Updated
    
    try:
        catalog_table = get_astropy_table_from_catalog(catalog_name, catalogs_dir)
        if catalog_table is None:
            raise HTTPException(status_code=404, detail=f"Could not load catalog '{catalog_name}'.")

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read catalog: {e}")

    # Detect coordinate columns
    ra_col_name, dec_col_name = detect_coordinate_columns(catalog_table.colnames)
    if not ra_col_name or not dec_col_name:
        raise HTTPException(status_code=500, detail="Could not detect RA/Dec columns in catalog")

    # Ensure RA and Dec columns are float type for SkyCoord
    try:
        # Handle cases where columns might be bytes
        if catalog_table[ra_col_name].dtype.kind == 'S':
             catalog_table[ra_col_name] = np.char.decode(catalog_table[ra_col_name])
        if catalog_table[dec_col_name].dtype.kind == 'S':
             catalog_table[dec_col_name] = np.char.decode(catalog_table[dec_col_name])
        
        catalog_table[ra_col_name] = catalog_table[ra_col_name].astype(float)
        catalog_table[dec_col_name] = catalog_table[dec_col_name].astype(float)
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=500, detail=f"Could not convert coordinate columns to numeric type: {e}")

    # Create SkyCoord objects for the catalog and the search position
    catalog_coords = SkyCoord(ra=catalog_table[ra_col_name], dec=catalog_table[dec_col_name], unit=(u.deg, u.deg), frame='icrs')
    search_coord = SkyCoord(ra=ra, dec=dec, unit=(u.deg, u.deg), frame='icrs')

    # Perform the cone search using separation method
    separations = search_coord.separation(catalog_coords)
    radius_angle = radius * u.arcsec
    
    # Find sources within the specified radius
    mask = separations < radius_angle
    idx = np.where(mask)[0]

    if len(idx) == 0:
        return {"sources": []}

    # Create a new table with the found sources
    nearby_sources_table = catalog_table[idx]
    
    # Add a column for the distance
    nearby_sources_table['distance_arcsec'] = separations[mask].to(u.arcsec).value
    
    # Sort by distance
    nearby_sources_table.sort('distance_arcsec')

    # Convert the result to a list of dictionaries
    sources_list = table_to_serializable(nearby_sources_table)

    return {"sources": sources_list}

@app.get("/flag-search/")
async def flag_search(catalog_name: str, flag_column: str):
    """
    Searches a catalog for entries where a given flag column is true.
    """
    catalogs_dir = Path(CATALOGS_DIRECTORY)  # Updated
    
    try:
        catalog_table = get_astropy_table_from_catalog(catalog_name, catalogs_dir)
        if catalog_table is None:
            raise HTTPException(status_code=404, detail=f"Could not load catalog '{catalog_name}'.")

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read catalog: {e}")

    if flag_column not in catalog_table.colnames:
        raise HTTPException(status_code=400, detail=f"Flag column '{flag_column}' not found in catalog.")

    try:
        column_data = catalog_table[flag_column]
        
        if column_data.dtype.kind in ['b', 'i']: # Boolean or integer
             mask = column_data.astype(bool)
        elif column_data.dtype.kind in ['U', 'S']: # String
             str_data_lower = np.char.lower(column_data.astype(str))
             true_values = ['true', 't', 'yes', 'y', '1']
             mask = np.isin(str_data_lower, true_values)
        else:
             mask = column_data.astype(bool)

        flagged_sources_table = catalog_table[mask]

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to filter by flag: {e}")

    if len(flagged_sources_table) == 0:
        return {"sources": []}

    sources_list = table_to_serializable(flagged_sources_table)

    return {"sources": sources_list}



# FIND AND REPLACE these exact classes in your main.py file:

from pydantic import BaseModel, validator
from typing import List, Literal

class RangeCondition(BaseModel):
    column_name: str
    operator: str
    value: str  # ONLY STRING - NO UNION!
    
    @validator('operator')
    def validate_operator(cls, v):
        valid_operators = ['>', '<', '>=', '<=', '==', '!=']
        if v not in valid_operators:
            raise ValueError(f"Operator must be one of: {', '.join(valid_operators)}")
        return v

class RangeSearchRequest(BaseModel):
    catalog_name: str
    conditions: List[RangeCondition]
    logical_operator: Literal['AND', 'OR']


# ALSO UPDATE THE ENDPOINT FUNCTION:

@app.post("/range-search/")
async def range_search(request: RangeSearchRequest):
    """
    Searches a catalog for entries matching a set of numeric, boolean, or string range conditions.
    Enhanced to handle dynamic type detection and validation.
    """
    catalogs_dir = Path(CATALOGS_DIRECTORY)  # Updated
    
    try:
        catalog_table = get_astropy_table_from_catalog(request.catalog_name, catalogs_dir)
        if catalog_table is None:
            raise HTTPException(status_code=404, detail=f"Could not load catalog '{request.catalog_name}'.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read catalog: {e}")

    all_masks = []
    
    for condition in request.conditions:
        if condition.column_name not in catalog_table.colnames:
            raise HTTPException(status_code=400, detail=f"Column '{condition.column_name}' not found in catalog.")

        column_data = catalog_table[condition.column_name]
        column_name = condition.column_name
        operator = condition.operator
        value_str = condition.value.strip()

        print(f"Processing condition: Column '{column_name}', Operator '{operator}', Value '{value_str}'")

        # Special handling for known string columns
        known_string_columns = ['galaxy', 'name', 'object_name', 'source_name', 'target', 'object_id']
        is_known_string_column = column_name.lower() in known_string_columns or any(term in column_name.lower() for term in ['galaxy', 'name', 'object', 'target'])

        # Step 1: Handle boolean columns
        if column_data.dtype.kind == 'b':
            # Convert string boolean values to actual booleans
            if value_str.lower() in ['true', 't', 'yes', 'y', '1']:
                value = True
            elif value_str.lower() in ['false', 'f', 'no', 'n', '0']:
                value = False
            else:
                raise HTTPException(status_code=400, detail=f"Invalid boolean value '{value_str}' for column '{column_name}'. Use true/false.")
            
            if operator != '==':
                raise HTTPException(status_code=400, detail=f"Only '==' operator is supported for boolean column '{column_name}'.")
            
            mask = (column_data == value)
            all_masks.append(mask)
            continue

        # Step 2: Handle explicit string columns or known string columns
        if column_data.dtype.kind in 'SU' or is_known_string_column:
            if operator not in ['==', '!=']:
                raise HTTPException(status_code=400, detail=f"Only '==' and '!=' operators are supported for string column '{column_name}'.")
            
            try:
                # Convert column data to string for comparison if needed
                if column_data.dtype.kind == 'S':  # Byte strings
                    str_column_data = np.char.decode(column_data, 'utf-8', errors='ignore')
                else:  # Unicode strings or other types
                    str_column_data = np.array([str(val) for val in column_data])
                
                # Perform case-insensitive comparison
                condition_value_str = value_str.lower()
                str_column_data_lower = np.char.lower(str_column_data.astype(str))
                
                if operator == '==':
                    mask = str_column_data_lower == condition_value_str
                else:  # !=
                    mask = str_column_data_lower != condition_value_str
                    
                all_masks.append(mask)
                continue
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Failed to process string column '{column_name}': {e}")

        # Step 3: Check if this looks like a string value being used on a potentially mixed column
        # If the value contains letters and isn't a known number format, treat as string
        is_string_value = bool(re.search(r'[a-zA-Z]', value_str)) and not re.match(r'^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$', value_str)
        
        if is_string_value:
            # String value - only allow equality operators
            if operator not in ['==', '!=']:
                raise HTTPException(status_code=400, detail=f"String values like '{value_str}' can only use '==' or '!=' operators on column '{column_name}'.")
            
            try:
                # Convert entire column to string for comparison
                str_column_data = np.array([str(val) for val in column_data])
                condition_value_lower = value_str.lower()
                str_column_data_lower = np.char.lower(str_column_data)
                
                if operator == '==':
                    mask = str_column_data_lower == condition_value_lower
                else:  # !=
                    mask = str_column_data_lower != condition_value_lower
                    
                all_masks.append(mask)
                continue
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Failed to process column '{column_name}' as text: {e}")

        # Step 4: Handle numeric operations
        # Try to convert string to number
        try:
            if '.' in value_str or 'e' in value_str.lower() or 'E' in value_str:
                numeric_value = float(value_str)
            else:
                # Try int first, then float
                try:
                    numeric_value = int(value_str)
                except ValueError:
                    numeric_value = float(value_str)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail=f"Cannot convert '{value_str}' to a number for numeric operation on column '{column_name}'. Use '==' or '!=' for text values.")

        # Check if column is actually numeric
        if column_data.dtype.kind not in 'iufc':  # integers, unsigned integers, floats, complex
            raise HTTPException(status_code=400, detail=f"Cannot use numeric operator '{operator}' on non-numeric column '{column_name}'. Use '==' or '!=' for text comparisons.")

        try:
            if operator == '>':
                mask = column_data > numeric_value
            elif operator == '<':
                mask = column_data < numeric_value
            elif operator == '>=':
                mask = column_data >= numeric_value
            elif operator == '<=':
                mask = column_data <= numeric_value
            elif operator == '==':
                mask = column_data == numeric_value
            elif operator == '!=':
                mask = column_data != numeric_value
            else:
                raise HTTPException(status_code=400, detail=f"Invalid operator '{operator}'.")
            
            all_masks.append(mask)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to apply numeric condition on '{column_name}': {e}")

    if not all_masks:
        return {"sources": []}

    try:
        if request.logical_operator == 'AND':
            final_mask = np.logical_and.reduce(all_masks)
        elif request.logical_operator == 'OR':
            final_mask = np.logical_or.reduce(all_masks)
        else:
            raise HTTPException(status_code=400, detail=f"Invalid logical operator '{request.logical_operator}'.")
        
        filtered_table = catalog_table[final_mask]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to combine filters: {e}")

    if len(filtered_table) == 0:
        return {"sources": []}

    sources_list = table_to_serializable(filtered_table)
    return {"sources": sources_list}
@app.get("/list-files/")
@app.get("/list-files/{path:path}")
async def list_files(path: str = ""):
    """List files and directories in a given path relative to the project root.
    
    Args:
        path: Relative path within the allowed directories (optional)
    """
    try:
        # Base directory is the prepared runtime directory. In pip/Jupyter/Colab
        # launches, uploads live under Path.cwd()/files/uploads, not beside the
        # installed main.py module.
        base_dir = Path.cwd().resolve()
        
        if not path:
            # For the root, list key directories
            key_dirs = ["files", CATALOGS_DIRECTORY, "kernels"]
            items = []
            for dir_name in key_dirs:
                dir_path = base_dir / dir_name
                if dir_path.is_dir():
                    items.append({
                        "name": dir_name,
                        "path": dir_name,
                        "type": "dir",
                        "size": 0,
                        "modified": dir_path.stat().st_mtime,
                    })
            return JSONResponse(content={
                "path": "",
                "parent_path": "",
                "current_path": "",
                "files": items,
                "items": items
            })

        # Security checks
        if ".." in path.split(os.path.sep):
            raise HTTPException(status_code=400, detail="Invalid path (contains '..')")

        current_path = (base_dir / path).resolve()

        # Enhanced security check
        if not current_path.is_relative_to(base_dir):
            raise HTTPException(status_code=403, detail="Access to this path is forbidden.")

        if not current_path.exists():
            raise HTTPException(status_code=404, detail=f"Directory not found: {path}")

        if not current_path.is_dir():
            raise HTTPException(status_code=400, detail="The specified path is not a directory.")

        # List directory contents
        items = []
        
        # Determine if we're in a files directory context
        is_files_context = path == FILES_DIRECTORY or path.startswith(FILES_DIRECTORY)
        
        # Get all items in the directory
        for item_path in current_path.iterdir():
            if item_path.name.startswith('.'):  # Skip hidden files
                continue

            try:
                stat_info = item_path.stat()
                is_directory = item_path.is_dir()
                
                # Always include directories
                if is_directory:
                    item_data = {
                        "name": item_path.name,
                        "path": str(item_path.relative_to(base_dir)),
                        "type": "dir",
                        "modified": stat_info.st_mtime,
                        "size": 0,
                    }
                    items.append(item_data)
                else:
                    # For files, apply filtering based on context
                    if is_files_context:
                        # In files directory, only show FITS files
                        file_ext = item_path.suffix.lower()
                        allowed_exts = ['.fits', '.fit', '.fts', '.csv', '.ecsv', '.tsv', '.txt']
                        if file_ext in allowed_exts:
                            item_data = {
                                "name": item_path.name,
                                "path": str(item_path.relative_to(base_dir)),
                                "type": "file",
                                "modified": stat_info.st_mtime,
                                "size": stat_info.st_size,
                            }
                            items.append(item_data)
                    else:
                        # In other directories, show all files
                        item_data = {
                            "name": item_path.name,
                            "path": str(item_path.relative_to(base_dir)),
                            "type": "file",
                            "modified": stat_info.st_mtime,
                            "size": stat_info.st_size,
                        }
                        items.append(item_data)
                
            except (FileNotFoundError, PermissionError) as e:
                print(f"Skipping {item_path} due to error: {e}")
                continue
        
        # Sort items: directories first, then files, both alphabetically
        items.sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
        
        # Calculate parent path
        parent = current_path.parent
        parent_path = ""
        # Check if parent is within base_dir and not the base_dir itself
        if parent.is_relative_to(base_dir) and parent != base_dir:
            parent_path = str(parent.relative_to(base_dir))
        elif current_path != base_dir and parent == base_dir:
            parent_path = ""  # at a key directory, parent is root

        # Return response compatible with both formats
        return JSONResponse(content={
            "path": path,
            "parent_path": parent_path,
            "current_path": path,
            "files": items,
            "items": items
        })
        
    except HTTPException:
        raise  # Re-raise HTTPException to let FastAPI handle it
    except Exception as e:
        print(f"Error in list_files for path '{path}': {e}")
        raise HTTPException(status_code=500, detail="An unexpected error occurred while listing files.")
@app.get("/load-file/{filepath:path}")
async def load_file(request: Request, filepath: str, hdu: int = Query(DEFAULT_HDU_INDEX)):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    try:
        base_dir = Path(FILES_DIRECTORY)
        file_path = base_dir / filepath
        
        if not file_path.exists():
            return JSONResponse(status_code=404, content={"error": f"File not found: {filepath}"})
        
        if ".." in Path(filepath).parts:
            return JSONResponse(status_code=403, content={"error": "Access denied: file is outside the files directory"})
        
        try:
            # Be tolerant of slightly malformed FITS and avoid hard failures
            with fits.open(str(file_path), ignore_missing_end=True, memmap=True, lazy_load_hdus=True) as hdul:
                if hdu < 0 or hdu >= len(hdul):
                    return JSONResponse(
                        status_code=400,
                        content={"error": f"Invalid HDU index: {hdu}. File has {len(hdul)} HDUs."}
                    )
                # JWST i2d files keep the picture in EXTNAME=SCI. HDU 0 is an empty
                # primary header, and treating it as the image makes tile setup crash.
                hdu = _resolve_image_hdu_index(hdul, hdu)
        except Exception as e:
            import traceback
            print("[load_file] Error checking/opening FITS:", e)
            print(traceback.format_exc())
            return JSONResponse(status_code=500, content={"error": f"Error checking HDU: {type(e).__name__}: {str(e)}"})

        # Persist in this session only
        session_data["current_fits_file"] = str(file_path)
        session_data["current_hdu_index"] = hdu
        # Reset cube slicing when a new file/HDU is selected
        session_data.pop("current_slice_index", None)
        session_data.pop("current_slice_count", None)

        # Per-session caches/generators
        session_tile_cache = session_data.setdefault("tile_cache", TileCache(max_size=TILE_CACHE_MAX_SIZE))
        session_tile_cache.clear()
        session_generators = session_data.setdefault("active_tile_generators", {})

        file_id = make_file_id(file_path, hdu)
        try:
            # Initialize the per-session tile generator
            session_generators[file_id] = SimpleTileGenerator(str(file_path), hdu)
        except Exception as e:
            import traceback
            print("[load_file] Failed to initialize tile generator:", e)
            print(traceback.format_exc())
            return JSONResponse(status_code=500, content={"error": f"Failed to initialize tile generator: {type(e).__name__}: {str(e)}"})

        # On Colab the file lives on slow Drive/FUSE storage; kick off the one-time
        # full read into RAM right away so the first tiles/histogram don't each have
        # to wait for (and duplicate) that read.
        if _NELOURA_IS_COLAB:
            try:
                loop = asyncio.get_running_loop()
                asyncio.create_task(
                    loop.run_in_executor(
                        app.state.thread_executor,
                        session_generators[file_id]._ensure_image_data_loaded,
                    )
                )
            except Exception:
                pass

        return JSONResponse(content={"message": f"File {filepath} set as active, HDU: {hdu}", "filepath": filepath, "hdu": hdu})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Failed to set active file: {str(e)}"})


## 3D endpoints removed


@app.get("/cube/set-slice/")
async def cube_set_slice(
    request: Request,
    slice_index: int = Query(..., ge=0, description="Cube slice/channel index (0-based)"),
    filepath: str | None = Query(None, description="Optional filepath; defaults to session current"),
    hdu: int | None = Query(None, description="Optional HDU; defaults to session current"),
):
    """
    In 2D mode, set the active cube slice for the current session so /fits-tile uses that slice.
    """
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    current_file = filepath or session_data.get("current_fits_file")
    if not current_file:
        raise HTTPException(status_code=400, detail="No current FITS file")
    hdu_index = int(hdu if hdu is not None else session_data.get("current_hdu_index", 0))

    # Resolve path for reading
    full_path = Path(current_file)
    if not full_path.exists():
        candidate = Path(FILES_DIRECTORY) / current_file
        if candidate.exists():
            full_path = candidate
    if not full_path.exists():
        raise HTTPException(status_code=404, detail=f"FITS file not found: {current_file}")

    def _fits_header_to_jsonable(hdr) -> dict | None:
        """
        Convert an astropy.io.fits.Header into a JSON-safe dict.
        Skips COMMENT/HISTORY and coerces numpy/scalar-ish types to Python primitives.
        """
        if hdr is None:
            return None
        out: dict = {}
        try:
            for k in hdr.keys():
                if k in ("COMMENT", "HISTORY"):
                    continue
                try:
                    v = hdr.get(k)
                except Exception:
                    continue
                if v is None:
                    out[k] = None
                    continue
                # numpy scalars -> python scalars
                try:
                    if hasattr(v, "item"):
                        v = v.item()
                except Exception:
                    pass
                # bytes -> string
                if isinstance(v, (bytes, bytearray)):
                    try:
                        v = v.decode("utf-8", errors="replace")
                    except Exception:
                        v = str(v)
                # Ensure basic JSON types; fallback to string
                if isinstance(v, (str, int, float, bool)) or v is None:
                    out[k] = v
                else:
                    out[k] = str(v)
        except Exception:
            return None
        return out

    # Clamp slice and build 2D slice
    axis3_meta = {}
    header_for_client = None
    with fits.open(full_path, ignore_missing_end=True, memmap=True, lazy_load_hdus=True) as hdul:
        if not (0 <= hdu_index < len(hdul)):
            raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")
        hdu_obj = hdul[hdu_index]
        data = hdu_obj.data
        if data is None or getattr(data, "ndim", 0) < 3:
            raise HTTPException(status_code=400, detail="HDU is not a cube (ndim < 3)")
        z_len = int(data.shape[0])
        si = int(slice_index)
        if si < 0 or si >= z_len:
            raise HTTPException(status_code=400, detail=f"Slice index out of range: {si} (0..{z_len-1})")
        slice2d = np.asarray(data[si, :, :])
        # Extract axis-3 metadata for UI units (channel -> physical)
        try:
            hdr = hdu_obj.header
            axis3_meta = {
                "ctype3": hdr.get("CTYPE3", None),
                "cunit3": hdr.get("CUNIT3", None),
                "crval3": hdr.get("CRVAL3", None),
                "cdelt3": hdr.get("CDELT3", None),
                "crpix3": hdr.get("CRPIX3", None),
            }
        except Exception:
            axis3_meta = {}
        # Apply WCS orientation correction to match how coordinates are interpreted elsewhere
        flip_y = False
        try:
            flip_y, _, corrected = analyze_wcs_orientation(hdu_obj.header, slice2d)
            if flip_y and corrected is not None:
                slice2d = np.asarray(corrected)
        except Exception:
            flip_y = False
        # Keep a JSON-safe header around if callers want to refresh WCS (optional)
        header_for_client = _fits_header_to_jsonable(hdu_obj.header)

    # Update session state
    session_data["current_fits_file"] = str(full_path)
    session_data["current_hdu_index"] = int(hdu_index)
    session_data["current_slice_index"] = int(si)
    session_data["current_slice_count"] = int(z_len)

    # Create (or reuse) a per-slice generator keyed by file_id
    file_id = _make_active_file_id(str(full_path), int(hdu_index), int(si))
    session_generators = session_data.setdefault("active_tile_generators", {})
    if file_id not in session_generators:
        loop = asyncio.get_running_loop()
        generator_instance = await loop.run_in_executor(app.state.thread_executor, SimpleTileGenerator, str(full_path), int(hdu_index), slice2d)
        # Mark flip state (slice already corrected) so downstream endpoints can expose flip_y
        try:
            if flip_y:
                setattr(generator_instance, "_flip_required", True)
                setattr(generator_instance, "_flip_applied", True)
        except Exception:
            pass
        session_generators[file_id] = generator_instance
    else:
        generator_instance = session_generators.get(file_id)

    # Clear per-session tile cache so old tiles don't bleed through
    try:
        session_tile_cache = session_data.setdefault("tile_cache", TileCache(max_size=TILE_CACHE_MAX_SIZE))
        session_tile_cache.clear()
    except Exception:
        pass

    # Apply persisted display settings so min/max/scaling stay consistent across slices
    try:
        _apply_display_settings_to_generator(generator_instance, _get_session_display_settings(session_data))
    except Exception:
        pass

    # Return fresh tile_info for this slice so the frontend uses correct width/height/maxLevel
    # (important if analyze_wcs_orientation rotates/transposes the slice).
    try:
        tile_info = generator_instance.get_minimal_tile_info()
        tile_info["flip_y"] = bool(flip_y)
    except Exception:
        tile_info = None

    return JSONResponse(content={
        "slice_index": int(si),
        "slice_count": int(z_len),
        "file_id": file_id,
        "flip_y": bool(flip_y),
        "axis3": axis3_meta,
        "tile_info": tile_info,
        # Optional header pass-through (can be large). Kept for compatibility with clients that
        # want to refresh their WCS cache immediately after slice changes.
        "wcs_header": header_for_client
    })


@app.get("/cube/overview/")
async def cube_overview(
    request: Request,
    slice_index: int = Query(..., ge=0, description="Cube slice/channel index (0-based)"),
    filepath: str | None = Query(None, description="Optional filepath; defaults to session current"),
    hdu: int | None = Query(None, description="Optional HDU; defaults to session current"),
):
    """
    Return a PNG overview for a specific cube slice WITHOUT caching.
    Applies analyze_wcs_orientation for correct orientation and current session display settings.
    """
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    current_file = filepath or session_data.get("current_fits_file")
    if not current_file:
        raise HTTPException(status_code=400, detail="No current FITS file")
    hdu_index = int(hdu if hdu is not None else session_data.get("current_hdu_index", 0))

    # Resolve path
    full_path = Path(current_file)
    if not full_path.exists():
        candidate = Path(FILES_DIRECTORY) / current_file
        if candidate.exists():
            full_path = candidate
    if not full_path.exists():
        raise HTTPException(status_code=404, detail=f"FITS file not found: {current_file}")

    # Read slice + apply orientation
    with fits.open(full_path, ignore_missing_end=True, memmap=True, lazy_load_hdus=True) as hdul:
        if not (0 <= hdu_index < len(hdul)):
            raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")
        hdu_obj = hdul[hdu_index]
        data = hdu_obj.data
        if data is None or getattr(data, "ndim", 0) < 3:
            raise HTTPException(status_code=400, detail="HDU is not a cube (ndim < 3)")
        z_len = int(data.shape[0])
        si = int(slice_index)
        if si < 0 or si >= z_len:
            raise HTTPException(status_code=400, detail=f"Slice index out of range: {si} (0..{z_len-1})")
        slice2d = np.asarray(data[si, :, :])
        try:
            flip_y, _, corrected = analyze_wcs_orientation(hdu_obj.header, slice2d)
            if flip_y and corrected is not None:
                slice2d = np.asarray(corrected)
        except Exception:
            pass

    # Build a temporary generator to reuse the existing overview pipeline (colormap/scaling)
    gen = SimpleTileGenerator(str(full_path), int(hdu_index), image_data=slice2d)
    try:
        # IMPORTANT: Previews must NOT inherit the viewer's dynamic range.
        # Always use preview defaults (grayscale + auto min/max).
        gen.color_map = 'grayscale'
        gen.scaling_function = 'asinh'
        gen.invert_colormap = False
        try:
            gen.min_value = None
            gen.max_value = None
        except Exception:
            pass
        try:
            gen._update_colormap_lut()
        except Exception:
            pass
        gen.ensure_overview_generated()
        if not gen.overview_image:
            raise HTTPException(status_code=404, detail="Overview not available")
        png = base64.b64decode(gen.overview_image)
    finally:
        try:
            gen.cleanup()
        except Exception:
            pass

    headers = {
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache",
    }
    return Response(content=png, media_type="image/png", headers=headers)
@app.get("/catalog-info/")
async def catalog_info(catalog_name: str):
    """Get information about a catalog file."""
    try:
        catalog_path = f"{CATALOGS_DIRECTORY}/{catalog_name}"  # Updated
        
        if not os.path.exists(catalog_path):
            return JSONResponse(
                status_code=404,
                content={"error": f"Catalog file not found: {catalog_name}"}
            )
        
        # Read the FITS catalog - use HDU 1 for tables
        try:
            with fits.open(catalog_path) as hdul:
                # Try HDU 1 first (most common for tables)
                table_hdu = 1
                
                # If HDU 1 is not a table, try to find a table HDU
                if not isinstance(hdul[table_hdu], (fits.BinTableHDU, fits.TableHDU)):
                    for i, hdu in enumerate(hdul):
                        if isinstance(hdu, (fits.BinTableHDU, fits.TableHDU)):
                            table_hdu = i
                            print(f"Found table in HDU {i}")
                            break
                
                # Get table data
                table = Table(hdul[table_hdu].data)
                print(f"Successfully loaded catalog info from HDU {table_hdu}: {catalog_name}")
                
                # Get column names
                columns = table.colnames
                
                # Count rows
                row_count = len(table)
                
                # Get sample data (first 5 rows)
                # Convert to simple Python types and handle NaN values
                sample_data = []
                for i in range(min(5, row_count)):
                    row_dict = {}
                    for col in columns:
                        val = table[col][i]
                        # Handle NaN values
                        if isinstance(val, (float, np.float32, np.float64)) and np.isnan(val):
                            row_dict[col] = "NaN"
                        # Handle numpy types
                        elif isinstance(val, (np.integer, np.floating, np.bool_)):
                            row_dict[col] = val.item()
                        # Handle other types
                        else:
                            try:
                                # Try to convert to a simple Python type
                                row_dict[col] = val.item() if hasattr(val, 'item') else val
                            except:
                                # If conversion fails, use string representation
                                row_dict[col] = str(val)
                    sample_data.append(row_dict)
                
                return JSONResponse(content={
                    "name": catalog_name,
                    "columns": columns,
                    "row_count": row_count,
                    "sample_data": sample_data
                })
        except Exception as e:
            print(f"Error in catalog_info: {e}")
            import traceback
            print(traceback.format_exc())
            return JSONResponse(
                status_code=500,
                content={"error": f"Failed to get catalog info: {str(e)}"}
            )
            
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to get catalog info: {str(e)}"}
        )



@app.post("/update-dynamic-range/")
async def update_dynamic_range(request: Request):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    data = await request.json()
    min_value = data.get('min_value')
    max_value = data.get('max_value')
    color_map = data.get('color_map')
    scaling_function = data.get('scaling_function')
    invert_colormap = bool(data.get('invert_colormap'))
    requested_file_id = data.get('file_id')

    if min_value is None or max_value is None:
        raise HTTPException(status_code=400, detail="Missing min_value or max_value")
    if color_map is None:
        raise HTTPException(status_code=400, detail="Missing color_map")
    if scaling_function is None:
        raise HTTPException(status_code=400, detail="Missing scaling_function")

    fits_file = session_data.get("current_fits_file")
    hdu_index = int(session_data.get("current_hdu_index", 0))
    slice_index = _current_session_slice_index(session_data)
    file_id = _make_active_file_id(fits_file, hdu_index, slice_index) if fits_file else None

    session_generators = session_data.setdefault("active_tile_generators", {})
    tile_generator = session_generators.get(file_id) if file_id else None
    # If client provided a file_id (e.g. slice-specific), prefer it when available.
    if requested_file_id and requested_file_id in session_generators:
        file_id = requested_file_id
        tile_generator = session_generators.get(file_id)
    if not file_id or not tile_generator:
        raise HTTPException(status_code=404, detail="Tile generator not found in this session or no file loaded.")

    tile_generator.min_value = float(min_value)
    tile_generator.max_value = float(max_value)
    resolved_color_map = resolve_color_map_key(color_map) or 'grayscale'
    if tile_generator.color_map != resolved_color_map:
        tile_generator.color_map = resolved_color_map
        tile_generator._update_colormap_lut()
    if tile_generator.scaling_function != scaling_function:
        tile_generator.scaling_function = scaling_function
    if getattr(tile_generator, "invert_colormap", False) != invert_colormap:
        tile_generator.invert_colormap = invert_colormap

    tile_generator.overview_image = None 

    # Persist for future slice changes (apply to newly created slice generators too)
    try:
        _set_session_display_settings(session_data, {
            "min_value": float(min_value),
            "max_value": float(max_value),
            "color_map": color_map,
            "scaling_function": scaling_function,
            "invert_colormap": bool(invert_colormap),
        })
    except Exception:
        pass

    return {
        "status": "success", 
        "new_min": tile_generator.min_value, 
        "new_max": tile_generator.max_value,
        "color_map": tile_generator.color_map,
        "scaling_function": tile_generator.scaling_function,
        "invert_colormap": bool(tile_generator.invert_colormap)
    }


import numpy as np
from astropy.io import fits
from astropy.wcs import WCS



from fastapi import Query, HTTPException
from fastapi.responses import JSONResponse
from pathlib import Path
import numpy as np
from astropy.io import fits
# Requires: from fastapi import Query, HTTPException
#           from fastapi.responses import JSONResponse
#           from pathlib import Path
#           import numpy as np
#           from astropy.io import fits



# Requires: from fastapi import Query, HTTPException
#           from fastapi.responses import JSONResponse
#           from pathlib import Path
#           from astropy.io import fits
#           from astropy.wcs import WCS
#           import numpy as np


class WorldToPixelPoint(BaseModel):
    ra: float
    dec: float
    index: Optional[int] = None


class WorldToPixelBatchRequest(BaseModel):
    points: List[WorldToPixelPoint]
    filepath: Optional[str] = None
    hdu: Optional[int] = None
    origin: Optional[str] = "top"


def _flip_y_from_header_quiet(header) -> bool:
    """
    Lightweight, non-logging variant of analyze_wcs_orientation(..., data=None)
    used in hot paths (e.g. /probe-pixel).
    """
    try:
        # CD matrix format
        if 'CD1_1' in header:
            cd11 = float(header.get('CD1_1', 0.0))
            cd12 = float(header.get('CD1_2', 0.0))
            cd21 = float(header.get('CD2_1', 0.0))
            cd22 = float(header.get('CD2_2', 0.0))
        # PC matrix format + CDELT
        elif 'PC1_1' in header:
            pc11 = float(header.get('PC1_1', 1.0))
            pc12 = float(header.get('PC1_2', 0.0))
            pc21 = float(header.get('PC2_1', 0.0))
            pc22 = float(header.get('PC2_2', 1.0))
            cdelt1 = float(header.get('CDELT1', 1.0))
            cdelt2 = float(header.get('CDELT2', 1.0))
            cd11 = pc11 * cdelt1
            cd12 = pc12 * cdelt1
            cd21 = pc21 * cdelt2
            cd22 = pc22 * cdelt2
        # Simple CDELT format
        else:
            cd11 = float(header.get('CDELT1', 1.0))
            cd12 = 0.0
            cd21 = 0.0
            cd22 = float(header.get('CDELT2', 1.0))

        determinant = cd11 * cd22 - cd12 * cd21
        flip_y = (determinant < 0)
        # If determinant is positive but Y scale is negative, still flip
        if cd22 < 0 and determinant > 0:
            flip_y = True
        # Near-singular: fall back to cd22 sign
        if abs(determinant) < 1e-15:
            flip_y = (cd22 < 0)
        return bool(flip_y)
    except Exception:
        return False


def _header_has_celestial_wcs(header) -> bool:
    """True when this HDU can decide its own north-up flip."""
    if header is None:
        return False
    try:
        ctype1 = str(header.get("CTYPE1", "") or "").upper()
        ctype2 = str(header.get("CTYPE2", "") or "").upper()
    except Exception:
        ctype1 = ctype2 = ""
    if any(token in ctype1 for token in ("RA", "GLON", "ELON", "HLON")):
        return True
    if any(token in ctype2 for token in ("DEC", "GLAT", "ELAT", "HLAT")):
        return True
    for key in ("CD1_1", "PC1_1", "CRVAL1"):
        if key in header:
            return True
    return "CDELT1" in header and "CDELT2" in header


def _same_pixel_grid(header, other) -> bool:
    try:
        width = int(header.get("NAXIS1") or 0)
        height = int(header.get("NAXIS2") or 0)
        other_width = int(other.get("NAXIS1") or 0)
        other_height = int(other.get("NAXIS2") or 0)
    except Exception:
        return False
    return width > 0 and height > 0 and width == other_width and height == other_height


def _orientation_header(hdul, hdu_index: int):
    """
    JWST ERR, CON, WHT, and variance extensions share the science pixel grid
    but omit the WCS. Use the SCI header so they stay upright with the science image.
    """
    header = hdul[int(hdu_index)].header
    if _header_has_celestial_wcs(header):
        return header
    fallback = None
    for hdu in hdul:
        other = getattr(hdu, "header", None)
        if other is None or not _header_has_celestial_wcs(other) or not _same_pixel_grid(header, other):
            continue
        name = str(other.get("EXTNAME", "") or "").strip().upper()
        if name == "SCI":
            return other
        if fallback is None:
            fallback = other
    return fallback or header


def _display_flip_y_for_open_hdu(hdul, hdu_index: int) -> bool:
    try:
        return bool(_flip_y_from_header_quiet(_orientation_header(hdul, hdu_index)))
    except Exception:
        return False


def _apply_display_flip(generator) -> None:
    """Mark a tile generator with the same Y flip the science image uses."""
    if generator is None:
        return
    hdul = getattr(generator, "_hdul", None)
    hdu_index = int(getattr(generator, "hdu_index", 0) or 0)
    if hdul is not None:
        flip_y = _display_flip_y_for_open_hdu(hdul, hdu_index)
    else:
        header = getattr(generator, "header", None)
        flip_y = bool(_flip_y_from_header_quiet(header)) if header is not None else False
    if not flip_y:
        return
    setattr(generator, "_flip_required", True)
    loaded = bool(getattr(generator, "_image_data_loaded", False))
    applied = bool(getattr(generator, "_flip_applied", False))
    data = getattr(generator, "image_data", None)
    if loaded and not applied and data is not None:
        try:
            generator.image_data = np.flipud(np.ascontiguousarray(data))
            generator._flip_applied = True
            generator.overview_image = None
            generator.overview_generated = False
        except Exception:
            pass


@app.get("/probe-pixel/")
async def probe_pixel(
    request: Request,
    x: int = Query(...),
    y: int = Query(...),
    origin: str = Query("bottom"),
    filepath: str | None = Query(None),
    hdu: int | None = Query(None),
):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    try:
        current_file = filepath or session_data.get("current_fits_file")
        if not current_file:
            raise HTTPException(status_code=400, detail="No current FITS file and no 'filepath' provided.")
        hdu_index = int(hdu if hdu is not None else session_data.get("current_hdu_index", 0))

        full_path = Path(current_file)
        if not full_path.exists():
            if not str(full_path).startswith(str(FILES_DIRECTORY)):
                full_path = Path(FILES_DIRECTORY) / current_file
        if not full_path.exists():
            raise HTTPException(status_code=404, detail=f"FITS file not found: {full_path}")

        header = None
        unit = None
        height = width = None
        used_generator = False
        applied_flip_y = False

        # No caching for probe-pixel: read only the needed pixel directly from the FITS on each request.
        # This avoids keeping extra per-session caches (and avoids copying/flipping full arrays).
        slice_index = _current_session_slice_index(session_data)

        # IMPORTANT: do_not_scale_image_data=True prevents Astropy from auto-applying BSCALE/BZERO
        # to the full array (which can force materialization into RAM). We'll scale only the one pixel.
        with fits.open(full_path, memmap=True, lazy_load_hdus=True, do_not_scale_image_data=True) as hdul:
            if not (0 <= hdu_index < len(hdul)):
                raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")
            h = hdul[hdu_index]
            header = h.header
            unit = header.get("BUNIT", None)
            data = h.data
            if data is None or getattr(data, "ndim", 0) < 2:
                raise HTTPException(status_code=400, detail="Selected HDU has no 2D image data.")

            arr = data
            if getattr(arr, "ndim", 0) > 2:
                # If cube: use current session slice (defaults to 0)
                if arr.ndim >= 3:
                    si = int(slice_index) if slice_index is not None else 0
                    si = max(0, min(int(arr.shape[0]) - 1, si))
                    arr = arr[si, :, :]
                else:
                    arr = arr[0] if arr.ndim == 3 else arr[0, 0]

            height, width = int(arr.shape[-2]), int(arr.shape[-1])

            # Determine flip_y from header only (cheap) WITHOUT noisy logging.
            applied_flip_y = _flip_y_from_header_quiet(header)

            x_idx = int(x)
            y_idx = int(height - 1 - y) if origin.lower().startswith("bottom") else int(y)
            if applied_flip_y:
                y_idx = int(height - 1 - y_idx)

            if not (0 <= x_idx < width and 0 <= y_idx < height):
                return JSONResponse(content={"value": None, "unit": unit, "x": x_idx, "y": y_idx,
                                             "origin": origin, "filepath": str(full_path),
                                             "hdu_index": hdu_index, "used_generator": used_generator,
                                             "applied_flip_y": applied_flip_y, "detail": "Out of bounds"}, status_code=200)
            try:
                raw_px = arr[y_idx, x_idx]
                # Apply FITS scaling for just this pixel (avoid scaling the full array).
                bscale = float(header.get("BSCALE", 1.0))
                bzero = float(header.get("BZERO", 0.0))
                # BLANK applies to integer arrays
                blank = header.get("BLANK", None)
                if blank is not None:
                    try:
                        if np.asarray(raw_px).dtype.kind in ("i", "u") and int(raw_px) == int(blank):
                            raw_px = np.nan
                    except Exception:
                        pass
                px = float(raw_px) * bscale + bzero
                if not np.isfinite(px):
                    px = None
            except Exception:
                px = None

            return JSONResponse(content={"value": px, "unit": unit, "x": x_idx, "y": y_idx, "origin": origin,
                                         "filepath": str(full_path), "hdu_index": hdu_index,
                                         "used_generator": used_generator, "applied_flip_y": applied_flip_y}, status_code=200)

        # (response returned inside FITS context above)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"probe-pixel failed: {e}")


@app.get("/pixel-to-world/")
async def pixel_to_world(
    request: Request,
    x: float = Query(...),
    y: float = Query(...),
    origin: str = Query("bottom"),
    filepath: str | None = Query(None),
    hdu: int | None = Query(None),
):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    try:
        current_file = filepath or session_data.get("current_fits_file")
        if not current_file:
            raise HTTPException(status_code=400, detail="No current FITS file and no 'filepath' provided.")
        hdu_index = int(hdu if hdu is not None else session_data.get("current_hdu_index", 0))

        full_path = Path(current_file)
        if not full_path.exists():
            if not str(full_path).startswith(str(FILES_DIRECTORY)):
                full_path = Path(FILES_DIRECTORY) / current_file
        if not full_path.exists():
            raise HTTPException(status_code=404, detail=f"FITS file not found: {full_path}")

        # Prefer session generator (cached WCS + flip state) to avoid per-request WCS construction.
        session_generators = session_data.setdefault("active_tile_generators", {})
        slice_index = _current_session_slice_index(session_data)
        file_id = _make_active_file_id(str(full_path), hdu_index, slice_index)
        gen = session_generators.get(file_id)

        w = getattr(gen, "wcs", None) if gen is not None else None
        header = getattr(gen, "header", None) if gen is not None else None
        height = int(getattr(gen, "height", 0)) if gen is not None else 0
        flip_y = bool(getattr(gen, "_flip_required", False)) if gen is not None else False

        if w is None or not getattr(w, "has_celestial", False) or height <= 0 or header is None:
            with fits.open(full_path, memmap=True, lazy_load_hdus=True) as hdul:
                if not (0 <= hdu_index < len(hdul)):
                    raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")
                h = hdul[hdu_index]
                header = h.header
                data = h.data
                if data is None or data.ndim < 2:
                    raise HTTPException(status_code=400, detail="Selected HDU has no 2D image data.")
                if data.ndim > 2:
                    data = data[0] if data.ndim == 3 else data[0, 0]
                height = int(data.shape[-2])
                try:
                    flip_y, _, _ = analyze_wcs_orientation(header, None)
                    flip_y = bool(flip_y)
                except Exception:
                    flip_y = False
                # Build WCS; for cubes, use the celestial (2D) part so pixel->world accepts x,y.
                w_full = WCS(header)
                w = w_full.celestial if getattr(w_full, "has_celestial", False) else w_full

        if not w or not getattr(w, "has_celestial", False):
            return JSONResponse(content={"ra": None, "dec": None, "detail": "No celestial WCS"}, status_code=200)

        # For some generators, `gen.wcs` can be a full N-D WCS. Use celestial subset so we can pass x,y.
        try:
            if getattr(w, "has_celestial", False) and int(getattr(w, "naxis", 2)) > 2:
                w = w.celestial
        except Exception:
            pass

        x_idx = float(x)
        y_idx = float(height - 1 - y) if origin.lower().startswith("bottom") else float(y)
        if flip_y:
            y_idx = float(height - 1 - y_idx)

        ra_deg, dec_deg = w.all_pix2world([[x_idx, y_idx]], 0)[0]
        ra = float(ra_deg) if np.isfinite(ra_deg) else None
        dec = float(dec_deg) if np.isfinite(dec_deg) else None

        return JSONResponse(content={"ra": ra, "dec": dec}, status_code=200)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"pixel-to-world failed: {e}")


@app.get("/wcs-orientation/")
async def wcs_orientation(
    request: Request,
    filepath: str | None = Query(None),
    hdu: int | None = Query(None),
):
    """
    Return the WCS orientation decision using the same Python logic as the backend renderer.

    This endpoint exists so frontend overlays can use the exact `analyze_wcs_orientation()` logic
    (including any backend-side nuances), rather than a JS heuristic.
    """
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    try:
        current_file = filepath or session_data.get("current_fits_file")
        if not current_file:
            raise HTTPException(status_code=400, detail="No current FITS file and no 'filepath' provided.")
        hdu_index = int(hdu if hdu is not None else session_data.get("current_hdu_index", 0))

        full_path = Path(current_file)
        if not full_path.exists():
            if not str(full_path).startswith(str(FILES_DIRECTORY)):
                full_path = Path(FILES_DIRECTORY) / current_file
        if not full_path.exists():
            raise HTTPException(status_code=404, detail=f"FITS file not found: {full_path}")

        # Prefer session generator flip state when available (matches displayed orientation).
        session_generators = session_data.setdefault("active_tile_generators", {})
        slice_index = _current_session_slice_index(session_data)
        file_id = _make_active_file_id(str(full_path), hdu_index, slice_index)
        gen = session_generators.get(file_id)
        if gen is not None:
            try:
                flip_y = bool(getattr(gen, "_flip_required", False))
                return JSONResponse(content={"flip_y": flip_y, "source": "generator"}, status_code=200)
            except Exception:
                pass

        # Fallback: compute directly from the header using the canonical function.
        with fits.open(full_path, memmap=True, lazy_load_hdus=True) as hdul:
            if not (0 <= hdu_index < len(hdul)):
                raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")
            header = hdul[hdu_index].header
            flip_y, determinant, _ = analyze_wcs_orientation(header, None)
            return JSONResponse(
                content={"flip_y": bool(flip_y), "determinant": float(determinant), "source": "header"},
                status_code=200
            )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"wcs-orientation failed: {e}")



@app.post("/world-to-pixel/")
async def world_to_pixel_batch(
    request: Request,
    payload: WorldToPixelBatchRequest,
):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    try:
        points = payload.points or []
        if not points:
            return JSONResponse(content={"pixels": [], "width": None, "height": None, "flip_y": False})

        fits_file = payload.filepath or session_data.get("current_fits_file")
        if not fits_file:
            raise HTTPException(status_code=400, detail="No current FITS file and no 'filepath' provided.")
        hdu_index = int(payload.hdu if payload.hdu is not None else session_data.get("current_hdu_index", 0))

        full_path = Path(fits_file)
        if not full_path.exists():
            candidate = Path(FILES_DIRECTORY) / fits_file
            if candidate.exists():
                full_path = candidate
        if not full_path.exists():
            raise HTTPException(status_code=404, detail=f"FITS file not found: {full_path}")

        # IMPORTANT: in cube mode the active tile generator is keyed by (filepath, hdu, slice_index).
        # If we use a slice-agnostic key here, we'll miss the active generator and lose the correct
        # height/flip_y (from analyze_wcs_orientation), causing mirrored/offset WCS-lock syncing.
        try:
            slice_index = _current_session_slice_index(session_data)
        except Exception:
            slice_index = None
        try:
            file_id = _make_active_file_id(str(full_path), hdu_index, slice_index)
        except Exception:
            file_id = make_file_id(full_path, hdu_index)
        session_generators = session_data.setdefault("active_tile_generators", {})
        tile_generator = session_generators.get(file_id)

        wcs_obj = None
        header_obj = None
        width = None
        height = None
        flip_required = False

        if tile_generator is not None:
            wcs_obj = getattr(tile_generator, "wcs", None)
            header_obj = getattr(tile_generator, "header", None)
            width = getattr(tile_generator, "width", None)
            height = getattr(tile_generator, "height", None)
            flip_required = bool(getattr(tile_generator, "_flip_required", False))

        if (wcs_obj is None or not getattr(wcs_obj, "has_celestial", False)) and header_obj is not None:
            try:
                prepared = _prepare_jwst_header_for_wcs(header_obj)
                wcs_obj = WCS(prepared)
            except Exception:
                wcs_obj = None

        if wcs_obj is None or not getattr(wcs_obj, "has_celestial", False):
            with fits.open(full_path, memmap=True, lazy_load_hdus=True) as hdul:
                if not (0 <= hdu_index < len(hdul)):
                    raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")
                hdu = hdul[hdu_index]
                header_obj = hdu.header
                data = hdu.data
                if data is not None and data.ndim >= 2:
                    height = int(data.shape[-2])
                    width = int(data.shape[-1])
                prepared = _prepare_jwst_header_for_wcs(header_obj)
                wcs_obj = WCS(prepared)
                try:
                    flip_required, _, _ = analyze_wcs_orientation(header_obj, None)
                except Exception:
                    pass

        pixels_out = []
        for idx, point in enumerate(points):
            out_index = point.index if point.index is not None else idx
            pixels_out.append({"x": None, "y": None, "valid": False, "index": out_index})

        valid_rows = []
        valid_indices = []
        for idx, point in enumerate(points):
            try:
                ra_val = float(point.ra)
                dec_val = float(point.dec)
            except (TypeError, ValueError):
                continue
            if not (np.isfinite(ra_val) and np.isfinite(dec_val)):
                continue
            valid_rows.append([ra_val, dec_val])
            valid_indices.append(idx)

        origin = (payload.origin or "top").lower()
        if wcs_obj is not None and getattr(wcs_obj, "has_celestial", False) and valid_rows:
            coords = np.array(valid_rows, dtype=float)
            try:
                # For cubes, use celestial subset so world->pixel accepts (ra,dec) rows.
                w_use = wcs_obj
                try:
                    if getattr(w_use, "has_celestial", False) and int(getattr(w_use, "naxis", 2)) > 2:
                        w_use = w_use.celestial
                except Exception:
                    w_use = wcs_obj
                pix = w_use.all_world2pix(coords, 0)
            except Exception:
                pix = None
            if pix is not None:
                for arr_idx, point_idx in enumerate(valid_indices):
                    out_index = pixels_out[point_idx]["index"]
                    x_val = pix[arr_idx][0]
                    y_val = pix[arr_idx][1]
                    if np.isfinite(x_val) and np.isfinite(y_val):
                        px = float(x_val)
                        py = float(y_val)
                        if origin.startswith("bottom") and height is not None and np.isfinite(py):
                            py = (float(height) - 1.0) - py
                        pixels_out[point_idx] = {"x": px, "y": py, "valid": True, "index": out_index}

        return JSONResponse(content={
            "pixels": pixels_out,
            "width": width,
            "height": height,
            "flip_y": bool(flip_required)
        })
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"world-to-pixel failed: {e}")



@app.get("/fits-binary/")
@app.get("/canfits-binary/")
async def fits_binary(
    request: Request,
    type: str = Query(None),
    ra: float = Query(None),
    dec: float = Query(None),
    catalog_name: str = Query(None),
    initialize_tiles: bool = Query(True),
    fast_loading: bool = Query(True),
    hdu: int = Query(None),
    slice: int = Query(None, description="Cube slice index (0-based) for 3D cubes; slice=0 or None = default"),
):
    try:
        # SED path unchanged
        if type == "sed" and ra is not None and dec is not None:
            return await fits_binary_for_sed(ra, dec, catalog_name)

        # Prefer per-session state; fall back to global app.state
        session = getattr(request.state, "session", None)
        session_data = session.data if session is not None else None

        if session_data is not None:
            fits_file = session_data.get("current_fits_file")
            hdu_index = int(hdu if hdu is not None else session_data.get("current_hdu_index", 0))
            if slice is not None:
                session_data["current_slice_index"] = int(slice)
        else:
            fits_file = getattr(app.state, "current_fits_file", None)
            hdu_index = hdu if hdu is not None else getattr(app.state, "current_hdu_index", 0)

        if not fits_file:
            return JSONResponse(status_code=400, content={"error": "No FITS file selected. Please select a file first."})

        # Persist chosen HDU back to session or global for consistency
        if session_data is not None:
            session_data["current_hdu_index"] = int(hdu_index)
        else:
            app.state.current_hdu_index = hdu_index

        # Resolve file path; if relative/basename, try under FILES_DIRECTORY
        if not os.path.exists(fits_file):
            candidate_path = os.path.join(str(FILES_DIRECTORY), fits_file) if not os.path.isabs(fits_file) else fits_file
            if os.path.exists(candidate_path):
                fits_file = candidate_path
            else:
                return JSONResponse(status_code=404, content={"error": f"FITS file not found: {fits_file}"})

        # Fast/tiled path: return JSON metadata and ensure a tile generator exists in-session
        try:
            _ = os.path.getsize(fits_file)
            if fast_loading:
                slice_index = _current_session_slice_index(session_data) if session_data is not None else None
                file_id = _make_active_file_id(fits_file, int(hdu_index), slice_index)
                if session_data is not None:
                    session_generators = session_data.setdefault("active_tile_generators", {})
                else:
                    # Only use the global store if no session
                    session_generators = active_tile_generators

                generator_instance = session_generators.get(file_id)
                if generator_instance is None:
                    # Header-only lazy init: avoid heavy image reads on cpah; return minimal info immediately
                    loop = asyncio.get_running_loop()
                    # For cube slice > 0, initialize generator with that 2D slice in memory
                    if slice_index is not None and int(slice_index) >= 0:
                        def _read_slice_sync():
                            with fits.open(fits_file, ignore_missing_end=True, memmap=True, lazy_load_hdus=True) as hdul:
                                hdu_obj = hdul[int(hdu_index)]
                                data = hdu_obj.data
                                if data is None or getattr(data, "ndim", 0) < 3:
                                    raise ValueError("Requested slice but HDU is not a cube")
                                si = int(slice_index)
                                if si < 0 or si >= int(data.shape[0]):
                                    raise ValueError(f"Invalid slice index: {si}")
                                slice2d = np.asarray(data[si, :, :])
                                try:
                                    flip_y, _, corrected = analyze_wcs_orientation(hdu_obj.header, slice2d)
                                    if flip_y and corrected is not None:
                                        slice2d = np.asarray(corrected)
                                except Exception:
                                    pass
                                return slice2d
                        slice2d = await loop.run_in_executor(app.state.thread_executor, _read_slice_sync)
                        generator_instance = await loop.run_in_executor(app.state.thread_executor, SimpleTileGenerator, fits_file, int(hdu_index), slice2d)
                        # Mark flip state for downstream consumers (even though slice is already corrected)
                        try:
                            header = getattr(generator_instance, "header", None)
                            if header is not None:
                                flip_y, _, _ = analyze_wcs_orientation(header, None)
                                if flip_y:
                                    setattr(generator_instance, "_flip_required", True)
                                    setattr(generator_instance, "_flip_applied", True)
                        except Exception:
                            pass
                    else:
                        generator_instance = await loop.run_in_executor(app.state.thread_executor, SimpleTileGenerator, fits_file, hdu_index)
                    session_generators[file_id] = generator_instance
                    # Apply persisted display settings (so slice changes keep same min/max/scaling)
                    try:
                        if session_data is not None:
                            _apply_display_settings_to_generator(generator_instance, _get_session_display_settings(session_data))
                    except Exception:
                        pass
                    # ERR/CON have no WCS; borrow the science image flip so they stay upright.
                    try:
                        _apply_display_flip(generator_instance)
                    except Exception:
                        pass
                    # Skip heavy warmups on Ceph; frontend will request overview when needed
                    pass
                else:
                    # Reused generator: set flip flag based on header without touching data
                    try:
                        header = getattr(generator_instance, "header", None)
                        if header is None:
                            # Read header in a worker thread
                            def _read_header_sync():
                                with fits.open(fits_file) as hdul:
                                    return hdul[hdu_index].header
                            loop = asyncio.get_running_loop()
                            header = await loop.run_in_executor(app.state.thread_executor, _read_header_sync)
                        _apply_display_flip(generator_instance)
                        if getattr(generator_instance, "_flip_required", False):
                            generator_instance.overview_image = None
                            generator_instance.overview_generated = False
                    except Exception as _e:
                        print(f"Orientation check on existing generator failed: {_e}")

                # Defer overview generation until explicitly requested by /fits-overview

                tile_info = generator_instance.get_minimal_tile_info()
                return JSONResponse(content={
                    "fast_loading": True,
                    "file_id": file_id,
                    "tile_info": tile_info,
                    "message": "Fast loading enabled. Use tile endpoints to fetch image data."
                })
        except Exception as e_init:
            logger.critical(f"Error in fast/tiled initialization: {e_init}", exc_info=True)
            # Fall through to non-tiled; frontend can handle the binary path as a fallback

        # Non-fast path: return binary with header + stats for initial render
        try:
            loop = asyncio.get_running_loop()
            fits_sem = getattr(app.state, "fits_init_semaphore", None)
            if fits_sem is None:
                fits_sem = asyncio.Semaphore(2)
                app.state.fits_init_semaphore = fits_sem
            async with fits_sem:
                binary_data, wcs_info, w_object = await loop.run_in_executor(app.state.thread_executor, _build_fits_binary_sync, fits_file, int(hdu_index))
            # Persist WCS for later use
            if wcs_info is not None:
                app.state.current_wcs = wcs_info
                app.state.current_wcs_object = w_object
            return Response(
                content=binary_data,
                media_type="application/octet-stream",
                headers={"Content-Disposition": "attachment; filename=fits_data.bin"},
            )
        except HTTPException:
            raise
        except Exception as e_nonfast:
            raise HTTPException(status_code=500, detail=f"Failed to build FITS binary: {e_nonfast}")

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error in fits_binary: {e}")
        import traceback
        print(traceback.format_exc())
        return JSONResponse(status_code=500, content={"error": str(e)})



def _load_image_data_and_header_corrected(fits_file: str, hdu_index: int):
    """Blocking helper: load image data and header, normalize dimensions, apply orientation correction."""
    with fits.open(fits_file, memmap=True, lazy_load_hdus=True) as hdul:
        if not (0 <= hdu_index < len(hdul)):
            raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")
        image_data = hdul[hdu_index].data
        header = hdul[hdu_index].header
        if image_data is None:
            raise HTTPException(status_code=400, detail=f"No image data found in HDU {hdu_index}.")
        if getattr(image_data, "ndim", 0) > 2:
            if image_data.ndim == 3:
                image_data = image_data[0, :, :]
            elif image_data.ndim == 4:
                image_data = image_data[0, 0, :, :]
        _, _, corrected_data = analyze_wcs_orientation(header, image_data)
        if corrected_data is not None:
            image_data = corrected_data
        return image_data, header


def _build_fits_binary_sync(fits_file: str, hdu_index: int):
    """Blocking helper: open FITS and build the binary payload and WCS info."""
    with fits.open(fits_file) as hdul:
        if hdu_index < 0 or hdu_index >= len(hdul):
            raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")
        hdu_obj = hdul[hdu_index]
        if not hasattr(hdu_obj, "data") or hdu_obj.data is None:
            raise HTTPException(status_code=400, detail=f"HDU {hdu_index} does not contain image data")
        image_data = hdu_obj.data
        if getattr(image_data, "ndim", 0) > 2:
            if image_data.ndim == 3:
                image_data = image_data[0, :, :]
            elif image_data.ndim == 4:
                image_data = image_data[0, 0, :, :]
        header = hdu_obj.header
        _, _, corrected_data = analyze_wcs_orientation(header, image_data)
        if corrected_data is not None:
            image_data = corrected_data

        if image_data is None:
            raise HTTPException(status_code=400, detail=f"No data in HDU {hdu_index} after potential slicing.")

        height, width = image_data.shape[-2:]
        valid_data = image_data[np.isfinite(image_data)]
        if valid_data.size == 0:
            min_value = 0.0
            max_value = 1.0
        else:
            min_value = float(np.percentile(valid_data, 0.5))
            max_value = float(np.percentile(valid_data, 99.5))
            if min_value >= max_value:
                min_value = float(np.min(valid_data))
                max_value = float(np.max(valid_data))
                if min_value >= max_value:
                    max_value = min_value + 1e-6

        wcs_info = None
        w_object = None
        try:
            w_object = WCS(_prepare_jwst_header_for_wcs(header))
            if w_object.has_celestial:
                wcs_info = {
                    "ra_ref": float(header.get("CRVAL1", 0)),
                    "dec_ref": float(header.get("CRVAL2", 0)),
                    "x_ref": float(header.get("CRPIX1", 0)),
                    "y_ref": float(header.get("CRPIX2", 0)),
                    "cd1_1": float(header.get("CD1_1", header.get("CDELT1", 0))),
                    "cd1_2": float(header.get("CD1_2", 0)),
                    "cd2_1": float(header.get("CD2_1", 0)),
                    "cd2_2": float(header.get("CD2_2", header.get("CDELT2", 0))),
                    "bunit": header.get("BUNIT", "")
                }
        except Exception:
            wcs_info = None
            w_object = None

        buffer = io.BytesIO()
        buffer.write(struct.pack("<i", width))
        buffer.write(struct.pack("<i", height))
        buffer.write(struct.pack("<f", min_value))
        buffer.write(struct.pack("<f", max_value))

        if wcs_info:
            buffer.write(struct.pack("<?", True))
            wcs_json = json.dumps(wcs_info)
            wcs_bytes = wcs_json.encode("utf-8")
            buffer.write(struct.pack("<i", len(wcs_bytes)))
            buffer.write(wcs_bytes)
        else:
            buffer.write(struct.pack("<?", False))
            buffer.write(struct.pack("<i", 0))

        bunit = header.get("BUNIT", "")
        bunit_bytes = bunit.encode("utf-8")
        buffer.write(struct.pack("<i", len(bunit_bytes)))
        if bunit_bytes:
            buffer.write(bunit_bytes)

        padding_bytes = (4 - (buffer.tell() % 4)) % 4
        buffer.write(b"\0" * padding_bytes)

        float_data = np.ascontiguousarray(image_data, dtype=np.float32)
        buffer.write(float_data.tobytes())

        binary_data = buffer.getvalue()
        return binary_data, wcs_info, w_object


def initialize_tile_generator_background(request: Request, file_id, fits_file, image_data, header, hdu_index):
    try:
        print(f"Initializing simple tile generator for {file_id} in background (session-scoped)")
        session = getattr(request.state, "session", None)
        if session is None:
            raise RuntimeError("Missing session in initialize_tile_generator_background")
        session_data = session.data

        tile_generator = SimpleTileGenerator(fits_file, hdu_index)
        session_generators = session_data.setdefault("active_tile_generators", {})
        session_generators[file_id] = tile_generator
        print(f"Simple tile generator initialized for {file_id} (session)")
    except Exception as e:
        print(f"Error initializing simple tile generator: {e}")
        import traceback
        print(traceback.format_exc())


def initialize_tile_generator(request: Request, file_id, fits_data):
    try:
        print(f"Initializing tile generator for {file_id} (session-scoped)")
        session = getattr(request.state, "session", None)
        if session is None:
            raise RuntimeError("Missing session in initialize_tile_generator")
        session_data = session.data

        session_generators = session_data.setdefault("active_tile_generators", {})

        if hasattr(fits_data, 'fits_file_path') and hasattr(fits_data, 'hdu_index'):
            session_generators[file_id] = SimpleTileGenerator(fits_data.fits_file_path, fits_data.hdu_index)
        else:
            fits_file = session_data.get("current_fits_file")
            hdu_index = int(session_data.get("current_hdu_index", 0))
            if fits_file:
                session_generators[file_id] = SimpleTileGenerator(fits_file, hdu_index)

        print(f"Tile generator initialized for {file_id} (session)")
    except Exception as e:
        print(f"Error in tile generator initialization: {e}")
        import traceback
        print(traceback.format_exc())
@app.get("/fits-overview/{quality}")
async def get_fits_overview(request: Request, quality: int = 0, file_id: str = Query(None)):
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    if not file_id:
        fits_file = session_data.get("current_fits_file")
        if not fits_file:
            raise HTTPException(status_code=404, detail="No FITS file loaded in session and no file_id provided")
        hdu_index = int(session_data.get("current_hdu_index", 0))
        slice_index = _current_session_slice_index(session_data)
        file_id = _make_active_file_id(fits_file, hdu_index, slice_index)

    session_generators = session_data.setdefault("active_tile_generators", {})
    tile_generator = session_generators.get(file_id)

    if not tile_generator:
        try:
            base_filename, hdu_str = file_id.rsplit(":", 1)
            # hdu_str can be "2" or "2,17" for cube slices
            hdu_parts = str(hdu_str).split(",", 1)
            hdu_idx_from_id = int(hdu_parts[0])
            slice_from_id = int(hdu_parts[1]) if len(hdu_parts) > 1 else None
            current_full_path = session_data.get("current_fits_file", None)
            if current_full_path:
                generator_instance = None
                if slice_from_id is None or slice_from_id <= 0:
                    generator_instance = SimpleTileGenerator(current_full_path, hdu_idx_from_id)
                else:
                    # Read requested slice as 2D for overview rendering
                    with fits.open(current_full_path, ignore_missing_end=True, memmap=True, lazy_load_hdus=True) as hdul:
                        hdu = hdul[hdu_idx_from_id]
                        data = hdu.data
                        if data is None or getattr(data, "ndim", 0) < 3:
                            raise HTTPException(status_code=400, detail="Requested slice but HDU is not a cube")
                        if slice_from_id < 0 or slice_from_id >= int(data.shape[0]):
                            raise HTTPException(status_code=400, detail=f"Invalid slice index: {slice_from_id}")
                        slice2d = np.asarray(data[slice_from_id, :, :])
                    generator_instance = SimpleTileGenerator(current_full_path, hdu_idx_from_id, image_data=slice2d)
                session_generators[file_id] = generator_instance
                tile_generator = generator_instance
            else:
                raise HTTPException(status_code=404, detail=f"Tile generator for {file_id} not found in this session")
        except Exception as e_reinit:
            raise HTTPException(status_code=500, detail=f"Failed to prepare tile generator for {file_id}: {str(e_reinit)}")

    try:
        tile_generator.ensure_overview_generated()
        if tile_generator.overview_image:
            return Response(content=base64.b64decode(tile_generator.overview_image), media_type="image/png")
            raise HTTPException(status_code=404, detail="Overview not available or empty")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error serving overview for {file_id}: {str(e)}")






@app.get("/fits/preview/")
async def fits_preview(
    request: Request,
    filepath: str = Query(..., description="FITS filepath relative to server files directory"),
    hdu: int | None = Query(None, description="Optional HDU index; if omitted, first image-like HDU is used"),
    slice_index: int | None = Query(None, ge=0, description="Optional cube slice/channel (0-based); defaults to 0 for cubes"),
    max_dim: int = Query(384, ge=64, le=8192, description="Max preview dimension (keeps aspect ratio)"),
    min_value: float | None = Query(None, description="Optional display min (overrides session for this preview only)"),
    max_value: float | None = Query(None, description="Optional display max (overrides session for this preview only)"),
    color_map: str | None = Query(None, description="Optional colormap (overrides session for this preview only)"),
    scaling_function: str | None = Query(None, description="Optional scaling function (overrides session for this preview only)"),
    invert_colormap: bool | None = Query(None, description="Optional invert flag (overrides session for this preview only)"),
    native_resolution: bool = Query(False, description="Render every source pixel without preview downsampling"),
    src_x: float | None = Query(None, description="Optional source-pixel crop origin X"),
    src_y: float | None = Query(None, description="Optional source-pixel crop origin Y"),
    src_w: float | None = Query(None, description="Optional source-pixel crop width"),
    src_h: float | None = Query(None, description="Optional source-pixel crop height"),
):
    """
    Return a PNG preview for an arbitrary FITS file from the file browser.

    - No caching (server returns no-store headers)
    - Applies flip_y orientation logic to match displayed orientation (quiet; no log spam)
    - For cubes (ndim>=3): uses the requested slice_index (default 0)
    - Normally returns a fast downsampled preview; native_resolution returns every source pixel
    """
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Missing session")
    session_data = session.data

    # Resolve path safely under FILES_DIRECTORY. In Colab, files/content is a
    # deliberate symlink to /content, so allow /content/drive paths as a special
    # notebook runtime case.
    base_dir = Path(FILES_DIRECTORY).resolve()
    raw_filepath = str(filepath or "").replace("\\", "/")
    if "\x00" in raw_filepath or any(part == ".." for part in raw_filepath.split("/")):
        raise HTTPException(status_code=400, detail="Invalid filepath")
    if raw_filepath.startswith("/content/drive/"):
        logical_candidate = Path(raw_filepath)
        candidate = logical_candidate.resolve()
    elif raw_filepath.startswith("content/drive/"):
        logical_candidate = Path("/" + raw_filepath)
        candidate = logical_candidate.resolve()
    else:
        # filepath coming from file browser is expected to be relative (e.g. "uploads/foo.fits")
        logical_candidate = base_dir / raw_filepath
        candidate = logical_candidate.resolve()
    try:
        logical_is_under_files = logical_candidate.is_relative_to(base_dir)
    except Exception:
        logical_is_under_files = False
    if not (logical_is_under_files or str(candidate).startswith(str(base_dir)) or str(candidate).startswith("/content/drive/")):
        raise HTTPException(status_code=400, detail="Invalid filepath")
    if not candidate.exists():
        raise HTTPException(status_code=404, detail=f"FITS file not found: {filepath}")

    is_colab_drive_preview = _is_colab_drive_path(candidate)

    # Load a 2D view for preview (and its header). IMPORTANT: do_not_scale_image_data=True
    # avoids Astropy auto-scaling that can materialize huge arrays into RAM.
    with fits.open(candidate, ignore_missing_end=True, memmap=True, lazy_load_hdus=True, do_not_scale_image_data=True) as hdul:
        hdu_index: int | None = int(hdu) if hdu is not None else None
        if hdu_index is not None:
            if not (0 <= hdu_index < len(hdul)):
                raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}. File has {len(hdul)} HDUs.")
            hdu_obj = hdul[hdu_index]
        else:
            hdu_obj = None
            for i, it in enumerate(hdul):
                if is_colab_drive_preview:
                    try:
                        ndim = int(it.header.get("NAXIS", 0) or 0)
                    except Exception:
                        ndim = 0
                else:
                    data = getattr(it, "data", None)
                    if data is None:
                        continue
                    ndim = getattr(data, "ndim", 0)
                if ndim >= 2:
                    hdu_obj = it
                    hdu_index = i
                    break
            if hdu_obj is None:
                raise HTTPException(status_code=400, detail="No image-like HDU found (ndim < 2).")

        header = hdu_obj.header
        # Extract basic metadata (no data load)
        try:
            naxis = int(header.get("NAXIS", 0) or 0)
        except Exception:
            naxis = 0
        dims = []
        for i in range(1, max(1, naxis) + 1):
            v = header.get(f"NAXIS{i}", None)
            try:
                if v is not None:
                    dims.append(int(v))
            except Exception:
                pass
        shape_str = "×".join(str(d) for d in dims) if dims else ""
        bunit_str = ""
        try:
            bunit_str = str(header.get("BUNIT", "") or "").strip()
        except Exception:
            bunit_str = ""

        # Radio metadata: beam + pixel scale (arcsec)
        bmaj_arcsec = ""
        bmin_arcsec = ""
        bpa_deg = ""
        try:
            bmaj = header.get("BMAJ", None)
            bmin = header.get("BMIN", None)
            bpa = header.get("BPA", None)
            if bmaj is not None and float(bmaj) != 0.0:
                bmaj_arcsec = str(float(bmaj) * 3600.0)
            if bmin is not None and float(bmin) != 0.0:
                bmin_arcsec = str(float(bmin) * 3600.0)
            if bpa is not None:
                bpa_deg = str(float(bpa))
        except Exception:
            bmaj_arcsec = ""
            bmin_arcsec = ""
            bpa_deg = ""

        pix_x_arcsec = ""
        pix_y_arcsec = ""
        try:
            # Prefer CD matrix if present
            if header.get("CD1_1", None) is not None:
                cd11 = float(header.get("CD1_1", 0.0))
                cd12 = float(header.get("CD1_2", 0.0))
                cd21 = float(header.get("CD2_1", 0.0))
                cd22 = float(header.get("CD2_2", 0.0))
                # Approx pixel scale along x/y axes (deg/pix)
                sx = math.sqrt(cd11 * cd11 + cd21 * cd21)
                sy = math.sqrt(cd12 * cd12 + cd22 * cd22)
                if sx and np.isfinite(sx):
                    pix_x_arcsec = str(abs(sx) * 3600.0)
                if sy and np.isfinite(sy):
                    pix_y_arcsec = str(abs(sy) * 3600.0)
            elif header.get("PC1_1", None) is not None:
                # PC + CDELT
                pc11 = float(header.get("PC1_1", 1.0))
                pc12 = float(header.get("PC1_2", 0.0))
                pc21 = float(header.get("PC2_1", 0.0))
                pc22 = float(header.get("PC2_2", 1.0))
                cdelt1 = float(header.get("CDELT1", 1.0))
                cdelt2 = float(header.get("CDELT2", 1.0))
                cd11 = pc11 * cdelt1
                cd12 = pc12 * cdelt1
                cd21 = pc21 * cdelt2
                cd22 = pc22 * cdelt2
                sx = math.sqrt(cd11 * cd11 + cd21 * cd21)
                sy = math.sqrt(cd12 * cd12 + cd22 * cd22)
                if sx and np.isfinite(sx):
                    pix_x_arcsec = str(abs(sx) * 3600.0)
                if sy and np.isfinite(sy):
                    pix_y_arcsec = str(abs(sy) * 3600.0)
            else:
                # Simple CDELT
                cdelt1 = header.get("CDELT1", None)
                cdelt2 = header.get("CDELT2", None)
                if cdelt1 is not None:
                    pix_x_arcsec = str(abs(float(cdelt1)) * 3600.0)
                if cdelt2 is not None:
                    pix_y_arcsec = str(abs(float(cdelt2)) * 3600.0)
        except Exception:
            pix_x_arcsec = ""
            pix_y_arcsec = ""
        data = hdu_obj.data
        if data is None or getattr(data, "ndim", 0) < 2:
            raise HTTPException(status_code=400, detail="Selected HDU has no 2D image data.")

        # Reduce N-D data to a single 2D plane (Y,X) for preview.
        # Many radio products are 4D (e.g., Stokes x Channel x Y x X).
        arr2d_view = data
        try:
            ndim = int(getattr(arr2d_view, "ndim", 0) or 0)
        except Exception:
            ndim = 0

        if ndim > 2:
            # Use slice_index for the FIRST leading axis, and 0 for any remaining leading axes.
            lead = ndim - 2
            idx = [0] * lead
            try:
                first_len = int(arr2d_view.shape[0])
            except Exception:
                first_len = 0
            si = int(slice_index) if slice_index is not None else 0
            if first_len > 0:
                si = max(0, min(first_len - 1, si))
            idx[0] = si
            sl = tuple(idx + [slice(None), slice(None)])
            arr2d_view = arr2d_view[sl]

        # Be defensive: squeeze/strip any remaining singleton axes, then ensure 2D.
        try:
            arr2d_view = np.squeeze(arr2d_view)
        except Exception:
            pass
        if getattr(arr2d_view, "ndim", 0) > 2:
            # If still >2D for any reason, take the first plane until 2D.
            while getattr(arr2d_view, "ndim", 0) > 2:
                arr2d_view = arr2d_view[0]

        # Compute a small preview directly from the memmap view (keep aspect ratio)
        h = int(arr2d_view.shape[-2])
        w = int(arr2d_view.shape[-1])
        if h <= 0 or w <= 0:
            raise HTTPException(status_code=400, detail="Invalid image dimensions")
        full_w, full_h = w, h
        crop_x = crop_y = 0
        crop_w, crop_h = w, h
        try:
            flip_y = _display_flip_y_for_open_hdu(hdul, int(hdu_index or 0))
        except Exception:
            flip_y = False
        if src_w is not None and src_h is not None and float(src_w) > 0 and float(src_h) > 0:
            # Query coordinates are in displayed PNG space (origin = top-left).
            # The FITS array is still native; convert Y before slicing, then
            # report the crop back in display space after the later flipud.
            dx0 = int(math.floor(float(src_x or 0)))
            dy0 = int(math.floor(float(src_y or 0)))
            dx1 = dx0 + max(1, int(math.ceil(float(src_w))))
            dy1 = dy0 + max(1, int(math.ceil(float(src_h))))
            dx0 = min(max(0, dx0), full_w)
            dy0 = min(max(0, dy0), full_h)
            dx1 = min(max(dx0, dx1), full_w)
            dy1 = min(max(dy0, dy1), full_h)
            if dx1 > dx0 and dy1 > dy0:
                if flip_y:
                    fy0 = full_h - dy1
                    fy1 = full_h - dy0
                else:
                    fy0, fy1 = dy0, dy1
                arr2d_view = arr2d_view[fy0:fy1, dx0:dx1]
                h = int(arr2d_view.shape[-2])
                w = int(arr2d_view.shape[-1])
                crop_x, crop_y = dx0, dy0
                crop_w, crop_h = w, h

        # Use a UNIFORM stride in both axes. For Colab Drive, avoid striding across
        # the full file because that becomes slow random I/O through Drive FUSE.
        # A contiguous central window is much faster and good enough for hover preview.
        if native_resolution or max(h, w) <= int(max_dim):
            stride = 1
            small = np.asarray(arr2d_view)
        elif is_colab_drive_preview:
            win_size = int(os.getenv("COLAB_DRIVE_PREVIEW_WINDOW", "1024"))
            win_h = max(1, min(h, win_size))
            win_w = max(1, min(w, win_size))
            y0 = max(0, h // 2 - win_h // 2)
            x0 = max(0, w // 2 - win_w // 2)
            window = arr2d_view[y0:y0 + win_h, x0:x0 + win_w]
            stride = max(1, int(math.ceil(max(win_h, win_w) / float(max_dim))))
            small = np.asarray(window[0:win_h:stride, 0:win_w:stride])
        else:
            # Using different strides (x != y) can make structures look "stretched" /
            # anisotropically aliased in the preview.
            stride = max(1, int(math.ceil(max(h, w) / float(max_dim))))
            small = np.asarray(arr2d_view[0:h:stride, 0:w:stride])

        # Apply FITS scaling to the small array only
        try:
            bscale = float(header.get("BSCALE", 1.0))
            bzero = float(header.get("BZERO", 0.0))
        except Exception:
            bscale, bzero = 1.0, 0.0
        try:
            blank = header.get("BLANK", None)
            if blank is not None and np.issubdtype(small.dtype, np.integer):
                small = small.astype(np.float32, copy=False)
                small[small == float(blank)] = np.nan
        except Exception:
            pass
        small = small.astype(np.float32, copy=False) * float(bscale) + float(bzero)

        # Flip Y if required (quiet, no expensive logging)
        try:
            if flip_y:
                small = np.flipud(small)
        except Exception:
            pass

        # Snapshot query overrides before using local names (zoom inset / file preview).
        q_min_value = min_value
        q_max_value = max_value
        q_color_map = color_map
        q_scaling_function = scaling_function
        q_invert_colormap = invert_colormap

        # Defaults: do not inherit the main viewer session unless query params say so.
        eff_color_map = (
            str(q_color_map).strip().lower()
            if q_color_map is not None and str(q_color_map).strip()
            else "grayscale"
        )
        eff_scaling = (
            str(q_scaling_function).strip().lower()
            if q_scaling_function is not None and str(q_scaling_function).strip()
            else "asinh"
        )
        eff_invert = bool(q_invert_colormap) if q_invert_colormap is not None else False

        # Same 1–99 percentile stretch as before, so faint emission stays visible.
        # Only non-finite pixels (blank JWST sky) are forced black afterwards.
        finite = small[np.isfinite(small)]
        invalid = ~np.isfinite(small)
        if finite.size == 0:
            vmin, vmax = 0.0, 1.0
        else:
            vmin = float(np.percentile(finite, 1.0))
            vmax = float(np.percentile(finite, 99.0))
            if not np.isfinite(vmin) or not np.isfinite(vmax) or vmin >= vmax:
                vmin = float(np.nanmin(finite))
                vmax = float(np.nanmax(finite))
                if not np.isfinite(vmin) or not np.isfinite(vmax) or vmin >= vmax:
                    vmin, vmax = 0.0, 1.0

        if q_min_value is not None:
            try:
                fv = float(q_min_value)
                if np.isfinite(fv):
                    vmin = fv
            except (TypeError, ValueError):
                pass
        if q_max_value is not None:
            try:
                fv = float(q_max_value)
                if np.isfinite(fv):
                    vmax = fv
            except (TypeError, ValueError):
                pass
        if not np.isfinite(vmin) or not np.isfinite(vmax):
            vmin, vmax = 0.0, 1.0
        elif vmin >= vmax:
            vmax = vmin + max(abs(float(vmin)) * 1e-9, 1e-9)

        # Normalize + scale (vectorized)
        data = np.nan_to_num(small, nan=vmin, posinf=vmax, neginf=vmin)
        delta = float(vmax - vmin)
        if not np.isfinite(delta) or delta <= 0.0:
            norm = np.full_like(data, 0.5, dtype=np.float32)
        else:
            t = (np.clip(data, vmin, vmax) - vmin) / delta
            sf = str(eff_scaling or "linear").lower()
            if sf == "logarithmic":
                norm = np.log1p(LOG_STRETCH_K * t) / np.log1p(LOG_STRETCH_K)
            elif sf == "sqrt":
                norm = np.sqrt(t)
            elif sf == "power":
                norm = t ** POWER_GAMMA
            elif sf == "asinh" and ASINH_BETA > 0:
                norm = np.arcsinh(ASINH_BETA * t) / np.arcsinh(ASINH_BETA)
            else:
                norm = t

        img8 = (np.clip(norm, 0.0, 1.0) * 255.0).astype(np.uint8)
        if eff_invert:
            img8 = 255 - img8
        if np.any(invalid):
            img8 = np.array(img8, copy=True)
            img8[invalid] = 0

        # Apply colormap LUT (fast, pure-Python colormap functions)
        _resolved_cm = resolve_color_map_key(eff_color_map)
        cmap_key = _resolved_cm if _resolved_cm else "grayscale"
        color_map_func = COLOR_MAPS_PY.get(cmap_key, COLOR_MAPS_PY["grayscale"])
        lut = np.zeros((256, 3), dtype=np.uint8)
        for i in range(256):
            lut[i] = color_map_func(i)
        rgb = lut[img8]

        from PIL import Image
        img = Image.fromarray(rgb, "RGB")
        buf = io.BytesIO()
        # Fast encode: no compression (keeps CPU low)
        img.save(buf, format="PNG", optimize=False, compress_level=0)
        png = buf.getvalue()

    headers = {
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "X-FITS-SHAPE": shape_str,
        "X-FITS-BUNIT": bunit_str,
        "X-FITS-BMAJ-ARCSEC": bmaj_arcsec,
        "X-FITS-BMIN-ARCSEC": bmin_arcsec,
        "X-FITS-BPA-DEG": bpa_deg,
        "X-FITS-PIXSCALE-X-ARCSEC": pix_x_arcsec,
        "X-FITS-PIXSCALE-Y-ARCSEC": pix_y_arcsec,
        "X-FITS-SOURCE-WIDTH": str(full_w),
        "X-FITS-SOURCE-HEIGHT": str(full_h),
        "X-FITS-CROP-X": str(crop_x),
        "X-FITS-CROP-Y": str(crop_y),
        "X-FITS-CROP-WIDTH": str(crop_w),
        "X-FITS-CROP-HEIGHT": str(crop_h),
        "X-FITS-VMIN": str(vmin),
        "X-FITS-VMAX": str(vmax),
        "X-FITS-PREVIEW-STRIDE": str(stride),
        "X-FITS-PREVIEW-MODE": "central" if is_colab_drive_preview else "full",
    }
    return Response(content=png, media_type="image/png", headers=headers)



def detect_coordinate_columns(colnames):
    """Detect RA and DEC column names from a list of column names."""
    ra_candidates = ra_columns
    dec_candidates = dec_columns
    
    ra_col = None
    dec_col = None
    
    # Find exact matches first
    for col in colnames:
        if col in ra_candidates and ra_col is None:
            ra_col = col
        if col in dec_candidates and dec_col is None:
            dec_col = col
    
    # If no exact matches, try partial matches
    if ra_col is None:
        for col in colnames:
            if any(candidate.lower() in col.lower() for candidate in ra_columns):
                ra_col = col
                break
    
    if dec_col is None:
        for col in colnames:
            if any(candidate.lower() in col.lower() for candidate in dec_columns):
                dec_col = col
                break
    
    return ra_col, dec_col
import json
import numpy as np
from fastapi import Query, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.responses import FileResponse
from pathlib import Path
import numpy as np
import json
from typing import Optional, Dict, Any, List

# ... existing code ...

@app.get("/download/{filepath:path}")
async def download_file(filepath: str, request: Request):
    """Serve a file for download if it resides under FILES_DIRECTORY/uploads."""
    try:
        base_dir = Path(FILES_DIRECTORY).resolve() / "uploads"
        target = (base_dir / filepath).resolve()
        if not str(target).startswith(str(base_dir)):
            raise HTTPException(status_code=403, detail="Access denied")
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        # Require a valid session (same as other endpoints)
        sid = request.headers.get('x-session-id') or request.query_params.get('sid')
        if not sid:
            raise HTTPException(status_code=401, detail="Missing session")
        return FileResponse(path=str(target), filename=target.name)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


REGION_UPLOAD_DIRECTORY = Path(FILES_DIRECTORY) / "regions"


class RegionImportRequest(BaseModel):
    filename: str
    fits_path: Optional[str] = None
    hdu_index: Optional[int] = None


def _region_session_data(request: Request) -> dict:
    session = getattr(request.state, "session", None)
    if session is None:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return session.data


def _region_upload_path(filename: str) -> Path:
    safe_name = Path(str(filename or "")).name
    if not safe_name or safe_name != str(filename) or Path(safe_name).suffix.lower() != ".reg":
        raise HTTPException(status_code=400, detail="A valid .reg filename is required")
    target = (REGION_UPLOAD_DIRECTORY / safe_name).resolve()
    base = REGION_UPLOAD_DIRECTORY.resolve()
    if target.parent != base:
        raise HTTPException(status_code=403, detail="Invalid region filename")
    return target


def _parse_ds9_regions(content: str):
    import warnings

    def _parse(text: str):
        with warnings.catch_warnings(record=True) as caught_items:
            warnings.simplefilter("always")
            try:
                result = Regions.parse(text, format="ds9")
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Malformed DS9 region file: {exc}") from exc
        return result, [str(item.message) for item in caught_items if str(item.message).strip()]

    parsed, parser_warnings = _parse(content)
    coordinate_frames = re.compile(
        r"(?im)^\s*(fk5|icrs|j2000|fk4|b1950|galactic|ecliptic|image|physical|detector|amplifier|linear)\s*$"
    )
    explicit_degree_coordinates = re.search(
        r"(?im)^\s*(?:circle|ellipse|box|polygon|line|point|text|annulus)\s*\([^)]*\d(?:\.\d+)?d\s*,",
        content,
    )
    if not parsed and not coordinate_frames.search(content) and explicit_degree_coordinates:
        parsed, inferred_warnings = _parse(f"fk5\n{content}")
        if parsed:
            parser_warnings = [
                "No DS9 coordinate frame was declared; coordinates with a 'd' suffix were interpreted as FK5."
            ] + inferred_warnings
    if not parsed:
        raise HTTPException(status_code=400, detail="DS9 region file does not contain any supported shapes")
    return parsed, parser_warnings


def _region_float(value) -> float:
    try:
        result = float(value)
    except Exception as exc:
        raise ValueError(f"Invalid region coordinate: {value}") from exc
    if not np.isfinite(result):
        raise ValueError("Region coordinate is not finite")
    return result


def _region_point(value) -> dict:
    return {"x": _region_float(value.x), "y": _region_float(value.y)}


def _region_visual(region) -> dict:
    visual = dict(getattr(region, "visual", {}) or {})
    meta = dict(getattr(region, "meta", {}) or {})
    color = visual.get("color") or visual.get("edgecolor") or meta.get("color") or "#38BDF8"
    width = visual.get("linewidth") or meta.get("width") or 2
    linestyle = visual.get("linestyle") or meta.get("dash") or "solid"
    if isinstance(linestyle, (tuple, list)):
        linestyle = "dashed"
    label = meta.get("text") or getattr(region, "text", "") or ""
    return {
        "borderColor": str(color),
        "borderWidth": max(0.5, min(16.0, _region_float(width))),
        "borderStyle": str(linestyle),
        "label": str(label),
    }


def _pixel_region_to_canvas_shape(region, index: int, source_name: str) -> dict:
    class_name = region.__class__.__name__
    visual = _region_visual(region)
    shape = {
        "id": f"imported-{hashlib.sha1(source_name.encode('utf-8')).hexdigest()[:10]}-{index}",
        "source": "ds9",
        "sourceFile": source_name,
        "importGroup": source_name,
        "createdAt": int(time.time() * 1000),
        **visual,
    }

    if class_name == "CirclePixelRegion":
        shape.update(type="circle", center=_region_point(region.center),
                     radius=_region_float(region.radius), readOnly=False)
    elif class_name == "RectanglePixelRegion":
        center = _region_point(region.center)
        width = _region_float(region.width)
        height = _region_float(region.height)
        angle = _region_float(region.angle.to_value(u.deg))
        if abs(angle) < 1e-10:
            shape.update(
                type="rectangle",
                x1=center["x"] - width / 2.0,
                y1=center["y"] - height / 2.0,
                x2=center["x"] + width / 2.0,
                y2=center["y"] + height / 2.0,
                readOnly=False,
            )
        else:
            shape.update(type="rotated_rectangle", center=center, width=width,
                         height=height, angle=angle, readOnly=True)
    elif class_name == "EllipsePixelRegion":
        angle = _region_float(region.angle.to_value(u.deg))
        shape.update(
            type="ellipse",
            center=_region_point(region.center),
            radiusX=_region_float(region.width) / 2.0,
            radiusY=_region_float(region.height) / 2.0,
            angle=angle,
            readOnly=abs(angle) >= 1e-10,
        )
    elif class_name == "PolygonPixelRegion":
        vertices = [
            {"x": _region_float(x), "y": _region_float(y)}
            for x, y in zip(region.vertices.x, region.vertices.y)
        ]
        shape.update(type="polygon", vertices=vertices, readOnly=True)
    elif class_name in {"CircleAnnulusPixelRegion", "EllipseAnnulusPixelRegion",
                        "RectangleAnnulusPixelRegion"}:
        shape.update(type="annulus", annulusType=class_name.replace("PixelRegion", ""),
                     center=_region_point(region.center), readOnly=True)
        if class_name == "CircleAnnulusPixelRegion":
            shape.update(innerRadius=_region_float(region.inner_radius),
                         outerRadius=_region_float(region.outer_radius))
        else:
            shape.update(
                innerWidth=_region_float(region.inner_width),
                outerWidth=_region_float(region.outer_width),
                innerHeight=_region_float(region.inner_height),
                outerHeight=_region_float(region.outer_height),
                angle=_region_float(region.angle.to_value(u.deg)),
            )
    elif class_name == "LinePixelRegion":
        shape.update(type="line", start=_region_point(region.start),
                     end=_region_point(region.end), readOnly=True)
    elif class_name == "PointPixelRegion":
        shape.update(type="point", center=_region_point(region.center), readOnly=True)
    elif class_name == "TextPixelRegion":
        shape.update(type="text", center=_region_point(region.center),
                     text=str(region.text or visual["label"] or ""), readOnly=True)
        if not shape["label"]:
            shape["label"] = shape["text"]
    else:
        raise ValueError(f"Unsupported DS9 geometry: {class_name}")
    return shape


def _resolve_region_import_wcs(session_data: dict, payload: RegionImportRequest):
    fits_path = payload.fits_path or session_data.get("current_fits_file")
    hdu_index = int(
        payload.hdu_index
        if payload.hdu_index is not None
        else session_data.get("current_hdu_index", 0)
    )
    if not fits_path:
        return None
    path = Path(str(fits_path))
    if not path.exists() and not path.is_absolute():
        path = Path(FILES_DIRECTORY) / path
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail=f"Active FITS file not found: {fits_path}")
    try:
        with fits.open(path, memmap=True, lazy_load_hdus=True) as hdul:
            if not (0 <= hdu_index < len(hdul)):
                raise HTTPException(status_code=400, detail=f"Invalid HDU index: {hdu_index}")
            header = _prepare_jwst_header_for_wcs(hdul[hdu_index].header)
            wcs_obj = WCS(header)
            if getattr(wcs_obj, "has_celestial", False):
                wcs_obj = wcs_obj.celestial
            return wcs_obj
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Unable to read active image WCS: {exc}") from exc


@app.post("/regions/upload")
async def upload_ds9_region(request: Request, file: UploadFile = File(...)):
    _region_session_data(request)
    original_name = Path(file.filename or "").name
    if Path(original_name).suffix.lower() != ".reg":
        raise HTTPException(status_code=400, detail="Only DS9 .reg files are accepted")
    content_bytes = await file.read()
    try:
        content = content_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="Region file must be UTF-8 text") from exc
    parsed, parser_warnings = _parse_ds9_regions(content)

    REGION_UPLOAD_DIRECTORY.mkdir(parents=True, exist_ok=True)
    safe_stem = _safe_filename_component(Path(original_name).stem, "regions")
    stored_name = f"{safe_stem}.reg"
    target = _region_upload_path(stored_name)
    if target.exists():
        stored_name = f"{safe_stem}-{secrets.token_hex(4)}.reg"
        target = _region_upload_path(stored_name)
    target.write_bytes(content_bytes)
    return {
        "filename": stored_name,
        "original_name": original_name,
        "shape_count": len(parsed),
        "warnings": parser_warnings,
    }


@app.get("/regions/files")
async def list_ds9_regions(request: Request):
    _region_session_data(request)
    REGION_UPLOAD_DIRECTORY.mkdir(parents=True, exist_ok=True)
    files = []
    for path in sorted(REGION_UPLOAD_DIRECTORY.glob("*.reg"), key=lambda item: item.stat().st_mtime, reverse=True):
        if not path.is_file():
            continue
        stat = path.stat()
        files.append({
            "filename": path.name,
            "size": stat.st_size,
            "modified": stat.st_mtime,
        })
    return {"files": files}


@app.post("/regions/open")
async def open_ds9_region(payload: RegionImportRequest, request: Request):
    session_data = _region_session_data(request)
    path = _region_upload_path(payload.filename)
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="Region file not found")
    try:
        content = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="Region file must be UTF-8 text") from exc
    parsed, parser_warnings = _parse_ds9_regions(content)
    needs_wcs = any(region.__class__.__name__.endswith("SkyRegion") for region in parsed)
    wcs_obj = _resolve_region_import_wcs(session_data, payload) if needs_wcs else None
    if needs_wcs and (wcs_obj is None or not getattr(wcs_obj, "has_celestial", False)):
        raise HTTPException(status_code=400, detail="A celestial WCS is required for sky-coordinate regions")

    shapes = []
    conversion_warnings = []
    for index, region in enumerate(parsed):
        try:
            pixel_region = region.to_pixel(wcs_obj) if region.__class__.__name__.endswith("SkyRegion") else region
            shapes.append(_pixel_region_to_canvas_shape(pixel_region, index, path.name))
        except Exception as exc:
            conversion_warnings.append(f"Region {index + 1}: {exc}")
    return {
        "filename": path.name,
        "shapes": shapes,
        "warnings": parser_warnings + conversion_warnings,
        "shape_count": len(shapes),
    }


class RegionVertex(BaseModel):
    x: float
    y: float


class RegionCutoutRequest(BaseModel):
    ra: float
    dec: float
    region_type: str
    region_id: Optional[str] = None
    radius_pixels: Optional[float] = None
    width_pixels: Optional[float] = None
    height_pixels: Optional[float] = None
    minor_radius_pixels: Optional[float] = None
    radius_arcsec: Optional[float] = None
    width_arcsec: Optional[float] = None
    height_arcsec: Optional[float] = None
    minor_radius_arcsec: Optional[float] = None
    angle_degrees: Optional[float] = None
    fits_path: Optional[str] = None
    hdu_index: Optional[int] = None
    vertices: Optional[List[RegionVertex]] = None
    galaxy_name: Optional[str] = None
    display_x: Optional[float] = None
    display_y: Optional[float] = None
    reference_fits_path: Optional[str] = None
    reference_hdu: Optional[int] = None

def _compute_arcsec_per_pixel(wcs: WCS) -> float:
    try:
        pixel_scales = wcs.proj_plane_pixel_scales()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Unable to determine WCS pixel scale") from exc

    if pixel_scales is None or len(pixel_scales) == 0:
        raise HTTPException(status_code=400, detail="WCS does not provide pixel scale information")

    try:
        scale_quantity = u.Quantity(pixel_scales, copy=False)
    except Exception:
        # Fallback: treat as plain float array in degrees/pixel
        scale_quantity = u.Quantity(np.asarray(pixel_scales, dtype=float), unit=u.deg)

    if scale_quantity.unit is u.dimensionless_unscaled:
        scale_quantity = scale_quantity * u.deg
    else:
        try:
            scale_quantity = scale_quantity.to(u.deg)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Unsupported pixel scale unit: {scale_quantity.unit}") from exc

    scales_arcsec = np.abs(scale_quantity.to_value(u.arcsec))

    finite = scales_arcsec[np.isfinite(scales_arcsec)]
    if finite.size == 0:
        raise HTTPException(status_code=400, detail="Pixel scale calculation produced non-finite values")
    return float(np.mean(finite))


def _compute_arcsec_per_pixel_xy(wcs: WCS) -> tuple[float, float]:
    """
    Return (arcsec_per_pixel_x, arcsec_per_pixel_y) for a celestial WCS.
    Falls back to the mean scale for both axes if only one scale is available.
    """
    try:
        pixel_scales = wcs.proj_plane_pixel_scales()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Unable to determine WCS pixel scale") from exc

    if pixel_scales is None or len(pixel_scales) == 0:
        raise HTTPException(status_code=400, detail="WCS does not provide pixel scale information")

    try:
        scale_quantity = u.Quantity(pixel_scales, copy=False)
    except Exception:
        scale_quantity = u.Quantity(np.asarray(pixel_scales, dtype=float), unit=u.deg)

    if scale_quantity.unit is u.dimensionless_unscaled:
        scale_quantity = scale_quantity * u.deg
    else:
        try:
            scale_quantity = scale_quantity.to(u.deg)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Unsupported pixel scale unit: {scale_quantity.unit}") from exc

    scales_arcsec = np.abs(scale_quantity.to_value(u.arcsec))
    finite = scales_arcsec[np.isfinite(scales_arcsec)]
    if finite.size == 0:
        raise HTTPException(status_code=400, detail="Pixel scale calculation produced non-finite values")

    # Typical celestial WCS: [sx, sy]
    if scales_arcsec.size >= 2 and np.isfinite(scales_arcsec[0]) and np.isfinite(scales_arcsec[1]):
        return float(scales_arcsec[0]), float(scales_arcsec[1])

    mean = float(np.mean(finite))
    return mean, mean


def _safe_filename_component(value: Optional[str], fallback: str, max_length: int = 80) -> str:
    candidate = (value or "").strip()
    if not candidate:
        candidate = fallback
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", candidate)
    sanitized = sanitized.strip("._-") or fallback
    return sanitized[:max_length]


def _build_hexagon_vertices(
    center_x: float,
    center_y: float,
    radius_x: float,
    radius_y: float,
    angle_degrees: float = 0.0,
) -> PixCoord:
    angles = (np.pi / 3.0) * np.arange(6) + (np.pi / 6.0)
    x = radius_x * np.cos(angles)
    y = radius_y * np.sin(angles)
    rotation = np.deg2rad(float(angle_degrees or 0.0))
    xs = center_x + x * np.cos(rotation) - y * np.sin(rotation)
    ys = center_y + x * np.sin(rotation) + y * np.cos(rotation)
    return PixCoord(x=np.asarray(xs, dtype=float), y=np.asarray(ys, dtype=float))


def _build_pixel_region(payload: RegionCutoutRequest, source_wcs: WCS, target_coord: SkyCoord):
    region_type = (payload.region_type or "").lower()
    if not region_type or not hasattr(source_wcs, "world_to_pixel"):
        return None

    try:
        center_x, center_y = source_wcs.world_to_pixel(target_coord)
    except Exception:
        return None

    if not (np.isfinite(center_x) and np.isfinite(center_y)):
        return None

    center = PixCoord(x=float(center_x), y=float(center_y))

    def _to_float(value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _positive(value):
        val = _to_float(value)
        return val if val and val > 0 else None

    try:
        arcsec_per_pixel = _compute_arcsec_per_pixel(source_wcs)
        arcsec_per_pixel_x, arcsec_per_pixel_y = _compute_arcsec_per_pixel_xy(source_wcs)
    except Exception:
        arcsec_per_pixel = arcsec_per_pixel_x = arcsec_per_pixel_y = None

    def _pixels_from_arcsec(value, scale):
        val = _positive(value)
        if val and scale and scale > 0:
            return val / scale
        return None

    has_angular_size = any(
        _positive(value)
        for value in (
            payload.radius_arcsec,
            payload.width_arcsec,
            payload.height_arcsec,
            payload.minor_radius_arcsec,
        )
    )

    # IMPORTANT:
    # The frontend may provide polygon vertices in "display coordinates" (e.g. after flip_y for viewer rendering).
    # For hexagon cutouts we build the region from the WCS-derived center + width/height instead of trusting
    # payload.vertices to avoid intermittent mask failures (falling back to a square cutout) and partial leaks.
    if payload.vertices and region_type != "hexagon" and not has_angular_size:
        xs = []
        ys = []
        for vertex in payload.vertices:
            xv = _to_float(vertex.x)
            yv = _to_float(vertex.y)
            if xv is None or yv is None:
                continue
            xs.append(xv)
            ys.append(yv)
        if len(xs) >= 3:
            vertices = PixCoord(x=np.asarray(xs, dtype=float), y=np.asarray(ys, dtype=float))
            return PolygonPixelRegion(vertices=vertices)

    if region_type == "circle":
        radius = _pixels_from_arcsec(payload.radius_arcsec, arcsec_per_pixel) or _positive(payload.radius_pixels)
        if radius:
            return CirclePixelRegion(center=center, radius=radius)

    elif region_type == "rectangle":
        width = _pixels_from_arcsec(payload.width_arcsec, arcsec_per_pixel_x) or _positive(payload.width_pixels)
        height = _pixels_from_arcsec(payload.height_arcsec, arcsec_per_pixel_y) or _positive(payload.height_pixels)
        if width and height:
            # Browser/display Y grows downward; FITS pixel Y grows upward.
            angle = -float(payload.angle_degrees or 0)
            return RectanglePixelRegion(center=center, width=width, height=height, angle=angle * u.deg)

    elif region_type == "ellipse":
        # Prefer explicit width/height when provided so we preserve whether the ellipse was
        # "tall" (major axis along Y) vs "wide" (major axis along X). If we only accept
        # major/minor, we lose orientation information and the cutout mask appears horizontal.
        width = _pixels_from_arcsec(payload.width_arcsec, arcsec_per_pixel_x) or _positive(payload.width_pixels)
        height = _pixels_from_arcsec(payload.height_arcsec, arcsec_per_pixel_y) or _positive(payload.height_pixels)
        if width and height:
            angle = -float(payload.angle_degrees or 0)
            return EllipsePixelRegion(center=center, width=width, height=height, angle=angle * u.deg)

        # Backward-compatibility fallback: major/minor (assumes major is along X)
        major = _pixels_from_arcsec(payload.radius_arcsec, arcsec_per_pixel) or _positive(payload.radius_pixels)
        minor = _pixels_from_arcsec(payload.minor_radius_arcsec, arcsec_per_pixel) or _positive(payload.minor_radius_pixels) or major
        if major and minor:
            return EllipsePixelRegion(center=center, width=2 * major, height=2 * minor, angle=0 * u.deg)

    elif region_type == "hexagon":
        width = _pixels_from_arcsec(payload.width_arcsec, arcsec_per_pixel_x) or _positive(payload.width_pixels)
        height = _pixels_from_arcsec(payload.height_arcsec, arcsec_per_pixel_y) or _positive(payload.height_pixels)
        if width and height:
            if abs(width - height) <= 1e-6:
                return RegularPolygonPixelRegion(
                    center=center,
                    nvertices=6,
                    radius=width / 2.0,
                    angle=(30.0 - float(payload.angle_degrees or 0.0)) * u.deg,
                )
            vertices = _build_hexagon_vertices(
                center.x,
                center.y,
                width / 2.0,
                height / 2.0,
                -float(payload.angle_degrees or 0.0),
            )
            return PolygonPixelRegion(vertices=vertices)

    return None


def _fits_paths_equal(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except Exception:
        return os.path.normpath(str(a)) == os.path.normpath(str(b))


def _world_from_display_pixel(fits_path: Path, hdu_index: int, x: float, y: float):
    """Convert displayed (origin=top, post-flip) pixels to RA/Dec with Astropy WCS."""
    with fits.open(str(fits_path), memmap=True, lazy_load_hdus=True) as hdul:
        if not (0 <= int(hdu_index) < len(hdul)):
            hdu_index = 0
        hdu = hdul[int(hdu_index)]
        data, header, wcs = _hdu_2d_celestial(hdu)
        if data is None or wcs is None or header is None:
            raise RuntimeError("Displayed FITS has no celestial WCS")
        height = int(data.shape[-2])
        flip_y = bool(_flip_y_from_header_quiet(header))
        y_idx = float(y)
        if flip_y:
            y_idx = float(height - 1 - y_idx)
        ra_deg, dec_deg = wcs.all_pix2world([[float(x), y_idx]], 0)[0]
        if not (np.isfinite(ra_deg) and np.isfinite(dec_deg)):
            raise RuntimeError("Display pixel is outside WCS")
        return float(ra_deg), float(dec_deg)


def _hdu_2d_celestial(hdu):
    if hdu is None:
        return None, None, None
    try:
        data = getattr(hdu, "data", None)
        header = getattr(hdu, "header", None)
        if data is None or header is None or getattr(data, "ndim", 0) < 2:
            return None, None, None
        while getattr(data, "ndim", 0) > 2:
            data = np.asarray(data[0])
        wcs_full = WCS(header)
        if not wcs_full.has_celestial:
            return None, None, None
        return data, header, wcs_full.celestial
    except Exception:
        return None, None, None


def _reproject_source_onto_reference_cutout(
    source_data,
    source_wcs,
    reference_path: Path,
    reference_hdu_index: int,
    target_coord: SkyCoord,
    cutout_size,
):
    """Sample another FITS onto the currently displayed image's WCS/orientation."""
    with fits.open(str(reference_path), memmap=True, lazy_load_hdus=True) as ref_hdul:
        ref_hdu = None
        if 0 <= int(reference_hdu_index) < len(ref_hdul):
            ref_hdu = ref_hdul[int(reference_hdu_index)]
        if _hdu_2d_celestial(ref_hdu)[2] is None:
            ref_hdu = None
            for candidate in ref_hdul:
                if _hdu_2d_celestial(candidate)[2] is not None:
                    ref_hdu = candidate
                    break
        ref_data, _ref_header, ref_wcs = _hdu_2d_celestial(ref_hdu)
        if ref_data is None or ref_wcs is None:
            raise RuntimeError("Displayed FITS has no celestial WCS to align against")
        ref_cutout = Cutout2D(
            ref_data,
            target_coord,
            cutout_size,
            wcs=ref_wcs,
            mode="partial",
            fill_value=np.nan,
        )
        reprojected, _footprint = reproject_interp(
            (np.asarray(source_data, dtype=np.float32), source_wcs),
            ref_cutout.wcs,
            shape_out=ref_cutout.data.shape,
            order=1,
        )
        return np.array(reprojected, copy=True), ref_cutout.wcs, ref_wcs


def _project_region_to_cutout(pixel_region, source_wcs: WCS, cutout_wcs: WCS):
    if pixel_region is None or cutout_wcs is None:
        return None
    try:
        sky_region = pixel_region.to_sky(source_wcs)
        return sky_region.to_pixel(cutout_wcs)
    except Exception as exc:
        logger.warning("Failed to project region to cutout WCS: %s", exc)
        return None


def _compute_region_mask(pixel_region, cutout_shape):
    if pixel_region is None:
        return None

    height, width = cutout_shape
    try:
        yy, xx = np.mgrid[0:height, 0:width]
        coords = PixCoord(x=xx + 0.5, y=yy + 0.5)
        mask = pixel_region.contains(coords)
        if mask is None:
            return None
        mask_array = np.asarray(mask, dtype=bool)
        if mask_array.shape != cutout_shape:
            return None
        return mask_array
    except Exception as exc:
        logger.warning("Failed to compute region mask: %s", exc, exc_info=True)
        return None

@app.post("/region-cutout/")
async def create_region_cutout(request: Request, payload: RegionCutoutRequest):
    """Create a FITS cutout from a region and save it to the uploads folder."""
    try:
        session = session_manager.get(request.headers.get('x-session-id'))
        if not session:
            raise HTTPException(status_code=401, detail="Missing or invalid session")
        
        session_data = session.data
        # Prefer an explicit payload target (used by zoom-inset "open another image")
        fits_file = payload.fits_path or session_data.get("current_fits_file")
        if not fits_file:
            raise HTTPException(status_code=400, detail="No FITS file currently loaded")

        base_dir = Path(__file__).parent.resolve()

        def _resolve_fits_path(candidate: str) -> Path:
            raw = Path(candidate.strip())
            candidate_paths = []
            try:
                if raw.is_absolute():
                    candidate_paths.append(raw)
            except Exception:
                pass
            candidate_paths.append((base_dir / raw))
            candidate_paths.append((FILES_ROOT / raw))

            normalized = candidate.strip().strip("/\\")
            lowered = normalized.lower()
            if lowered.startswith('files/'):
                trimmed = normalized.split('/', 1)[1]
                candidate_paths.append((FILES_ROOT / trimmed))
                candidate_paths.append((base_dir / trimmed))

            seen = set()
            for path_candidate in candidate_paths:
                try:
                    resolved = path_candidate.expanduser().resolve()
                except Exception:
                    continue
                if resolved in seen:
                    continue
                seen.add(resolved)
                if resolved.exists():
                    return resolved
            raise HTTPException(status_code=404, detail=f"FITS file not found: {candidate}")

        fits_path = _resolve_fits_path(fits_file)
        
        # Prefer an explicit payload HDU when provided (do not override with session HDU)
        hdu_index = int(payload.hdu_index if payload.hdu_index is not None else session_data.get("current_hdu_index", 0))
        
        # Load the FITS file
        with fits.open(str(fits_path), memmap=True, lazy_load_hdus=True) as hdul:
            hdu = hdul[hdu_index]
            image_data = hdu.data
            header = hdu.header.copy()
            
            if image_data is None or image_data.ndim < 2:
                raise HTTPException(status_code=400, detail="Invalid image data")

            # If this is a cube (or higher-dim), take the first plane so Cutout2D receives 2D.
            # (Zoom inset is a 2D view; cube slicing is handled elsewhere in the app.)
            try:
                while getattr(image_data, "ndim", 0) > 2:
                    image_data = np.asarray(image_data[0])
            except Exception:
                pass
            
            # Get WCS
            try:
                wcs_full = WCS(header)
                if not wcs_full.has_celestial:
                    raise HTTPException(status_code=400, detail="No celestial WCS found")
                # Use the celestial sub-WCS so world_to_pixel expects (RA, Dec) even for 3D/4D WCS headers.
                wcs = wcs_full.celestial
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"Failed to parse WCS: {str(e)}")
            
            # Convert RA/Dec to pixel coordinates.  Prefer displayed pixel coords
            # (origin=top, matching OpenSeadragon) so ALMA SIN / flip_y cannot
            # send the cutout to the mirrored side of the galaxy.
            reference_file = payload.reference_fits_path or session_data.get("current_fits_file")
            ref_hdu_index = int(
                payload.reference_hdu
                if payload.reference_hdu is not None
                else (session_data.get("current_hdu_index", 0) or 0)
            )
            try:
                ra_deg = float(payload.ra)
                dec_deg = float(payload.dec)
                if payload.display_x is not None and payload.display_y is not None:
                    if reference_file:
                        try:
                            reference_path = _resolve_fits_path(str(reference_file))
                            ra_deg, dec_deg = _world_from_display_pixel(
                                reference_path,
                                ref_hdu_index,
                                float(payload.display_x),
                                float(payload.display_y),
                            )
                            debug_wcs_info_seed = {
                                "display_pixel": {
                                    "x": float(payload.display_x),
                                    "y": float(payload.display_y),
                                }
                            }
                        except Exception as display_err:
                            logger.warning(
                                "Display-pixel WCS lookup failed (%s); using payload RA/Dec",
                                display_err,
                                exc_info=True,
                            )
                            debug_wcs_info_seed = {}
                    else:
                        debug_wcs_info_seed = {}
                else:
                    debug_wcs_info_seed = {}
                target_coord = SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg, frame='icrs')
                px, py = wcs.world_to_pixel(target_coord)
                if not (np.isfinite(px) and np.isfinite(py)):
                    raise HTTPException(status_code=400, detail="Coordinates outside image bounds")
            except HTTPException:
                raise
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"Failed to convert coordinates: {str(e)}")

            pixel_region = _build_pixel_region(payload, wcs, target_coord)
            arcsec_per_pixel = _compute_arcsec_per_pixel(wcs)
            arcsec_per_pixel_x, arcsec_per_pixel_y = _compute_arcsec_per_pixel_xy(wcs)
            debug_wcs_info = {
                "fits_path": str(fits_path),
                "hdu_index": hdu_index,
                "source_shape": [int(image_data.shape[-2]), int(image_data.shape[-1])],
                "source_crval": [header.get("CRVAL1"), header.get("CRVAL2")],
                "source_crpix": [header.get("CRPIX1"), header.get("CRPIX2")],
                "source_cdelt": [header.get("CDELT1"), header.get("CDELT2")],
                "source_cd": [
                    [header.get("CD1_1"), header.get("CD1_2")],
                    [header.get("CD2_1"), header.get("CD2_2")],
                ],
                "source_pc": [
                    [header.get("PC1_1"), header.get("PC1_2")],
                    [header.get("PC2_1"), header.get("PC2_2")],
                ],
                "pixel_scale_arcsec": {
                    "mean": arcsec_per_pixel,
                    "x": arcsec_per_pixel_x,
                    "y": arcsec_per_pixel_y,
                },
                "target_world": {"ra": ra_deg, "dec": dec_deg},
                "target_pixel": {"x": float(px), "y": float(py)},
            }
            try:
                debug_wcs_info.update(debug_wcs_info_seed)
            except Exception:
                pass

            def _positive_float(value):
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    return None
                return value if value > 0 else None

            region_type = (payload.region_type or "").lower()
            size_arcsec = 10.0
            size_arcsec_xy = None  # Optional (y_arcsec, x_arcsec) for rectangular cutouts

            if region_type == 'circle':
                radius_arcsec = _positive_float(payload.radius_arcsec)
                radius = _positive_float(payload.radius_pixels)
                if radius_arcsec:
                    size_arcsec = radius_arcsec * 2
                elif radius:
                    size_arcsec = radius * arcsec_per_pixel * 2
            elif region_type in ['rectangle', 'hexagon']:
                width_arcsec = _positive_float(payload.width_arcsec)
                height_arcsec = _positive_float(payload.height_arcsec)
                width = _positive_float(payload.width_pixels)
                height = _positive_float(payload.height_pixels)
                if width_arcsec and height_arcsec:
                    size_arcsec_xy = (
                        max(2.0, height_arcsec),
                        max(2.0, width_arcsec),
                    )
                    size_arcsec = max(width_arcsec, height_arcsec)
                elif width and height:
                    # Preserve aspect ratio of the requested region by using a rectangular cutout size.
                    # Cutout2D supports a 2-tuple size; this avoids "vertical ellipse -> horizontal/square cutout" confusion.
                    size_arcsec_xy = (
                        max(2.0, height * arcsec_per_pixel_y),
                        max(2.0, width * arcsec_per_pixel_x),
                    )
                    size_arcsec = max(width, height) * arcsec_per_pixel
            elif region_type == 'ellipse':
                width_arcsec = _positive_float(payload.width_arcsec)
                height_arcsec = _positive_float(payload.height_arcsec)
                width = _positive_float(payload.width_pixels)
                height = _positive_float(payload.height_pixels)
                if width_arcsec and height_arcsec:
                    size_arcsec_xy = (
                        max(2.0, height_arcsec),
                        max(2.0, width_arcsec),
                    )
                    size_arcsec = max(width_arcsec, height_arcsec)
                elif width and height:
                    size_arcsec_xy = (
                        max(2.0, height * arcsec_per_pixel_y),
                        max(2.0, width * arcsec_per_pixel_x),
                    )
                    size_arcsec = max(width, height) * arcsec_per_pixel
                else:
                    major_arcsec = _positive_float(payload.radius_arcsec)
                    major = _positive_float(payload.radius_pixels)
                    if major_arcsec:
                        size_arcsec = major_arcsec * 2
                    elif major:
                        size_arcsec = major * arcsec_per_pixel * 2

            # A rotated shape occupies a larger axis-aligned FITS cutout.  The
            # preview is drawn into that same bounding box and clipped by the
            # rotated region, so these dimensions must match or the image is
            # stretched/zoomed relative to the border.
            angle_degrees = float(payload.angle_degrees or 0.0)
            if size_arcsec_xy is not None and region_type in {'rectangle', 'ellipse', 'hexagon'}:
                height_arcsec, width_arcsec = size_arcsec_xy
                angle_radians = math.radians(angle_degrees)
                cos_angle = abs(math.cos(angle_radians))
                sin_angle = abs(math.sin(angle_radians))
                if region_type == 'ellipse':
                    bbox_width = math.sqrt(
                        (width_arcsec * cos_angle) ** 2 + (height_arcsec * sin_angle) ** 2
                    )
                    bbox_height = math.sqrt(
                        (width_arcsec * sin_angle) ** 2 + (height_arcsec * cos_angle) ** 2
                    )
                elif region_type == 'hexagon':
                    phases = (np.pi / 3.0) * np.arange(6) + (np.pi / 6.0)
                    local_x = (width_arcsec / 2.0) * np.cos(phases)
                    local_y = (height_arcsec / 2.0) * np.sin(phases)
                    rotated_x = local_x * math.cos(angle_radians) - local_y * math.sin(angle_radians)
                    rotated_y = local_x * math.sin(angle_radians) + local_y * math.cos(angle_radians)
                    bbox_width = float(np.max(rotated_x) - np.min(rotated_x))
                    bbox_height = float(np.max(rotated_y) - np.min(rotated_y))
                else:
                    bbox_width = width_arcsec * cos_angle + height_arcsec * sin_angle
                    bbox_height = width_arcsec * sin_angle + height_arcsec * cos_angle
                size_arcsec_xy = (max(2.0, bbox_height), max(2.0, bbox_width))
                size_arcsec = max(size_arcsec_xy)

            size_arcsec = max(size_arcsec, 2.0)

            # Create cutout.  If the source is a different FITS than the map
            # currently on screen (Replace with Map), reproject onto that
            # displayed WCS so rotation/flip/pixel scale match.
            try:
                cutout_size = (size_arcsec * u.arcsec)
                if size_arcsec_xy is not None:
                    # Cutout2D expects (ny, nx) i.e. (y, x)
                    cutout_size = (size_arcsec_xy[0] * u.arcsec, size_arcsec_xy[1] * u.arcsec)

                aligned_to_display = False
                output_wcs = None
                region_wcs = wcs
                cutout_data = None
                if payload.fits_path and reference_file:
                    try:
                        reference_path = _resolve_fits_path(str(reference_file))
                        if not _fits_paths_equal(reference_path, fits_path):
                            cutout_data, output_wcs, region_wcs = _reproject_source_onto_reference_cutout(
                                image_data,
                                wcs,
                                reference_path,
                                ref_hdu_index,
                                target_coord,
                                cutout_size,
                            )
                            aligned_to_display = True
                            pixel_region = _build_pixel_region(payload, region_wcs, target_coord)
                            debug_wcs_info["aligned_to_display"] = True
                            debug_wcs_info["reference_fits"] = str(reference_path)
                    except Exception as align_err:
                        logger.warning(
                            "Replacement WCS alignment failed (%s); using native cutout",
                            align_err,
                            exc_info=True,
                        )
                        cutout_data = None
                        output_wcs = None
                        region_wcs = wcs

                if cutout_data is None:
                    cutout = Cutout2D(
                        image_data,
                        target_coord,
                        cutout_size,
                        wcs=wcs,
                        mode='partial',
                        fill_value=np.nan
                    )
                    cutout_data = np.array(cutout.data, copy=True)
                    output_wcs = cutout.wcs
                    region_wcs = wcs
                    debug_wcs_info["aligned_to_display"] = False

                debug_wcs_info["cutout_size_arcsec"] = (
                    [float(size_arcsec_xy[0]), float(size_arcsec_xy[1])]
                    if size_arcsec_xy is not None
                    else float(size_arcsec)
                )
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"Failed to create cutout: {str(e)}")

            region_mask_array = None
            mask_fraction = None
            try:
                projected_region = _project_region_to_cutout(pixel_region, region_wcs, output_wcs)
                mask_bool = _compute_region_mask(projected_region, cutout_data.shape)
                if mask_bool is not None and mask_bool.any():
                    mask_fraction = float(mask_bool.mean())
                    cutout_data = np.where(mask_bool, cutout_data, np.nan)
                    region_mask_array = mask_bool.astype(np.float32)
            except Exception as mask_err:
                logger.warning("Failed to apply %s region mask: %s", payload.region_type, mask_err, exc_info=True)
                region_mask_array = None
                mask_fraction = None

            # Create new header from cutout WCS
            cutout_header = output_wcs.to_header()
            cutout_header['NAXIS1'] = cutout_data.shape[1]
            cutout_header['NAXIS2'] = cutout_data.shape[0]
            cutout_header['NAXIS'] = 2
            debug_wcs_info["cutout_shape"] = [int(cutout_data.shape[0]), int(cutout_data.shape[1])]
            debug_wcs_info["cutout_crval"] = [cutout_header.get("CRVAL1"), cutout_header.get("CRVAL2")]
            debug_wcs_info["cutout_crpix"] = [cutout_header.get("CRPIX1"), cutout_header.get("CRPIX2")]
            
            # Copy important keywords from original header
            for key in ['BUNIT', 'BSCALE', 'BZERO', 'BMAJ', 'BMIN', 'BPA']:
                if key in header:
                    cutout_header[key] = header[key]
            
            # Generate descriptive filename (galaxy, region type, RA/DEC, timestamp)
            timestamp = int(time.time())
            galaxy_source = (
                payload.galaxy_name
                or session_data.get("current_galaxy_name")
                or session_data.get("last_selected_galaxy")
                or SED_DEFAULT_GALAXY_NAME
            )
            galaxy_slug = _safe_filename_component(galaxy_source, SED_DEFAULT_GALAXY_NAME)
            region_slug = _safe_filename_component(payload.region_type or "region", "region")
            filename = f"{region_slug}_RA{ra_deg:.4f}_DEC{dec_deg:.4f}_{timestamp}.fits"
            
            # Save to uploads folder
            uploads_dir = _resolve_uploads_dir()
            uploads_dir.mkdir(parents=True, exist_ok=True)
            output_path = uploads_dir / filename
            
            hdus = [fits.PrimaryHDU(data=cutout_data, header=cutout_header)]
            if region_mask_array is not None:
                mask_hdu = fits.ImageHDU(data=region_mask_array.astype(np.float32), name="REGIONMASK")
                mask_hdu.header['COMMENT'] = "Mask values > 0 follow the requested region footprint"
                hdus.append(mask_hdu)

            fits.HDUList(hdus).writeto(output_path, overwrite=True)

            response_payload = {
                "success": True,
                "filename": filename,
                "path": f"files/uploads/{filename}",
                "size_arcsec": size_arcsec,
                "size_arcsec_xy": list(size_arcsec_xy) if size_arcsec_xy is not None else [size_arcsec, size_arcsec],
                "mask_applied": region_mask_array is not None,
                "debug": debug_wcs_info,
            }
            if mask_fraction is not None:
                response_payload["mask_fraction"] = mask_fraction
            return response_payload
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating region cutout: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Internal error: {str(e)}")

import gzip
import io
import asyncio
import logging
logger = logging.getLogger(__name__)
import struct
import json
import gzip
from io import BytesIO
from fastapi import Query, Request, HTTPException
from fastapi.responses import Response
from pathlib import Path
from typing import Optional
import numpy as np


from functools import lru_cache
def sanitize(val):
    try:
        if hasattr(val, "item"):
            val = val.item()
        if isinstance(val, (bytes, bytearray)):
            return val.decode("utf-8", errors="ignore")
        if isinstance(val, (float, np.floating)):
            return None if not math.isfinite(float(val)) else float(val)
        if isinstance(val, (np.integer,)):
            return int(val)
        return val
    except Exception:
        return None


@lru_cache(maxsize=16)
def _get_table_cached(catalogs_dir_str: str, catalog_name: str):
    catalogs_dir = Path(catalogs_dir_str)
    tbl = get_astropy_table_from_catalog(catalog_name, catalogs_dir)
    if tbl is None:
        raise HTTPException(status_code=404, detail=f"Could not load catalog '{catalog_name}'.")
    return tbl

@app.get("/catalog-binary-raw/{catalog_name:path}")
async def catalog_binary_raw(
    request: Request,
    catalog_name: str,
    page: int = Query(1, ge=1, description="Page number (1-based)"),
    limit: int = Query(1e07, ge=1, le=1e08, description="Items per page"),
    columns: Optional[str] = Query(None, description="Comma-separated list of columns to include in metadata (optional)"),
    search: Optional[str] = Query(None, description="Search term for filtering (case-insensitive contains across columns)"),
    sort_by: Optional[str] = Query(None, description="Column to sort by (name)"),
    sort_order: str = Query("asc", regex="^(asc|desc)$", description="Sort order"),
    filters: Optional[str] = Query(None, description="JSON string of column filters: { col: { type: 'contains'|'equals'|'range', value|min|max } }"),
    stats: bool = Query(False, description="Include column statistics (reserved)"),
    ra_col: Optional[str] = Query(None, description="Override RA column name"),
    dec_col: Optional[str] = Query(None, description="Override DEC column name"),
    size_col: Optional[str] = Query(None, description="Override size/radius column name"),
    color_col: Optional[str] = Query(None, description="Column to prefetch for color coding"),
):
    from io import BytesIO
    import struct, gzip, numpy as np
    from fastapi.responses import Response, JSONResponse

    catalogs_dir = Path(CATALOGS_DIRECTORY)
    # Resolve uploaded paths as well (e.g., files/uploads/...) like /catalog-columns
    try:
        base_dir = Path(".").resolve()
        direct = base_dir / catalog_name
        in_catalogs = base_dir / CATALOGS_DIRECTORY / catalog_name
        if direct.is_file():
            # load_catalog_data below expects a full path string; we still need table for boolean columns
            # So set catalogs_dir to the base of direct path to satisfy get_astropy_table_from_catalog
            catalogs_dir = base_dir
        elif in_catalogs.is_file():
            catalogs_dir = base_dir / CATALOGS_DIRECTORY
    except Exception:
        pass
    # Resolve uploaded paths as well (e.g., files/uploads/...) like /catalog-columns
    try:
        base_dir = Path(".").resolve()
        direct = base_dir / catalog_name
        in_catalogs = base_dir / CATALOGS_DIRECTORY / catalog_name
        in_files = base_dir / FILES_DIRECTORY / catalog_name
        in_uploads = base_dir / UPLOADS_DIRECTORY / catalog_name
        if direct.is_file():
            catalogs_dir = base_dir
        elif in_catalogs.is_file():
            catalogs_dir = base_dir / CATALOGS_DIRECTORY
        elif in_uploads.is_file():
            catalogs_dir = base_dir / UPLOADS_DIRECTORY
        elif in_files.is_file():
            catalogs_dir = base_dir / FILES_DIRECTORY
    except Exception:
        pass
    try:
        # Hard cap page size to keep responses small regardless of caller
        try:
            limit = int(limit)
        except Exception:
            limit = 5000
        limit = min(max(limit, 1), 500)

        # 1) Load table once from cache (no re-read on every page)
        table = _get_table_cached(str(catalogs_dir.resolve()), catalog_name)

        total_items = len(table)

        # Prepare filtering mask across the full table
        mask = np.ones(total_items, dtype=bool)

        # Determine candidate columns for search/filters
        requested_cols = None
        if columns:
            requested_cols = [c.strip() for c in columns.split(",") if c.strip() and c.strip() in table.colnames]
        candidate_cols = requested_cols if requested_cols is not None else list(table.colnames)

        # Apply simple search (contains on any candidate column)
        if search:
            s = str(search).lower()
            matched = np.zeros(total_items, dtype=bool)
            for col_name in candidate_cols:
                try:
                    col = table[col_name]
                    # Convert to strings safely
                    vals = np.array([str(x).lower() if x is not None else '' for x in col])
                    matched |= np.char.find(vals, s) >= 0
                except Exception:
                    continue
            mask &= matched

        # Apply advanced column filters if provided
        if filters:
            try:
                filter_dict = json.loads(filters)
                if isinstance(filter_dict, dict):
                    for col_name, cfg in filter_dict.items():
                        if col_name not in table.colnames or not isinstance(cfg, dict):
                            continue
                        col = table[col_name]
                        try:
                            kind = cfg.get('type')
                            if kind == 'range':
                                vmin = cfg.get('min')
                                vmax = cfg.get('max')
                                arr = np.array(col, dtype=float)
                                cond = np.ones_like(arr, dtype=bool)
                                if vmin is not None:
                                    try:
                                        cond &= arr >= float(vmin)
                                    except Exception:
                                        cond &= False
                                if vmax is not None:
                                    try:
                                        cond &= arr <= float(vmax)
                                    except Exception:
                                        cond &= False
                                mask &= cond
                            elif kind == 'equals':
                                value = cfg.get('value')
                                # Try numeric compare first, fallback to string
                                try:
                                    arr = np.array(col, dtype=float)
                                    valf = float(value)
                                    cond = arr == valf
                                except Exception:
                                    vals = np.array([str(x) for x in col])
                                    cond = vals == str(value)
                                mask &= cond
                            elif kind == 'contains':
                                value = cfg.get('value')
                                if value is not None:
                                    vals = np.array([str(x).lower() if x is not None else '' for x in col])
                                    cond = np.char.find(vals, str(value).lower()) >= 0
                                    mask &= cond
                        except Exception:
                            # Ignore broken filters on this column
                            continue
            except json.JSONDecodeError:
                pass

        # limit already capped above

        # Indices after filtering
        filtered_indices = np.where(mask)[0]

        # Sorting
        if sort_by:
            try:
                if sort_by in table.colnames:
                    col = table[sort_by]
                    try:
                        vals = np.array(col, dtype=float)
                    except Exception:
                        vals = np.array([str(x) for x in col])
                else:
                    # sort by derived columns like 'ra'/'dec' handled later after detection
                    col = None
                    vals = None
                if vals is not None:
                    order = np.argsort(vals[filtered_indices])
                else:
                    order = np.argsort(filtered_indices)
                if sort_order == 'desc':
                    order = order[::-1]
                filtered_indices = filtered_indices[order]
            except Exception:
                pass

        # Pagination window
        total_filtered = int(filtered_indices.size)
        start_idx = (page - 1) * limit
        end_idx = min(start_idx + limit, total_filtered)
        if start_idx >= total_filtered:
            page_indices = np.arange(0, 0, dtype=int)
        else:
            page_indices = filtered_indices[start_idx:end_idx]

        # 2) Core numeric fields, best-effort RA/DEC and radius-like detection
        ra_col_detected, dec_col_detected = detect_coordinate_columns(table.colnames)

        radius_candidates = [
            "radius_pixels", "radius", "rad", "size", "fwhm",  "bmaj", "r_eff",  "r_kron", "r_petro"
        ]
        def find_radius_col(cols):
            for key in radius_candidates:
                for col in cols:
                    if key.lower() in col.lower():
                        return col
            return None
        radius_col = find_radius_col(table.colnames)

        # Apply overrides if provided and valid
        try:
            if ra_col and ra_col in table.colnames:
                ra_col_detected = ra_col
            if dec_col and dec_col in table.colnames:
                dec_col_detected = dec_col
            if size_col and size_col in table.colnames:
                radius_col = size_col
        except Exception:
            pass

        ra_array = np.zeros(end_idx - start_idx, dtype=np.float64)
        dec_array = np.zeros(end_idx - start_idx, dtype=np.float64)
        x_array = np.zeros(end_idx - start_idx, dtype=np.float32)  # placeholder
        y_array = np.zeros(end_idx - start_idx, dtype=np.float32)  # placeholder
        radius_array = np.full(end_idx - start_idx, 5.0, dtype=np.float32)

        # 3) Limit metadata columns if requested (already intersected earlier)
        # requested_cols computed above

        # metadata keys to exclude (core numeric names)
        numeric_fields = {'ra', 'dec', 'x_pixels', 'y_pixels', 'radius_pixels'}

        # 4) Build metadata only for current page rows
        metadata_list = []
        # RA/DEC normalizers (same logic as in catalog_binary)
        def _parse_sexagesimal(s: str, is_ra: bool) -> float:
            try:
                import re
                txt = str(s).strip().lower()
                # Extract up to 3 numeric tokens from formats like 23h34m25.89s, 23:34:25.89, 23 34 25.89
                nums = re.findall(r'[+-]?\d+(?:\.\d+)?', txt)
                if not nums:
                    return float('nan')
                a0 = float(nums[0])
                a1 = float(nums[1]) if len(nums) > 1 else 0.0
                a2 = float(nums[2]) if len(nums) > 2 else 0.0
                sign = -1.0 if a0 < 0 else 1.0
                a0 = abs(a0)
                val = a0 + a1/60.0 + a2/3600.0
                if is_ra:
                    return sign * val * 15.0
                return sign * val
            except Exception:
                return float('nan')

        def _normalize_coord(val, is_ra: bool, col_name: str = None) -> float:
            try:
                if isinstance(val, str):
                    out = _parse_sexagesimal(val, is_ra)
                    if np.isfinite(out):
                        return out
                    val = float(val)
                if isinstance(val, (int, float, np.number)):
                    v = float(val)
                    if not np.isfinite(v):
                        return float('nan')
                    # radians
                    if abs(v) <= (2*np.pi + 1e-6):
                        return v * (180.0/np.pi)
                    # hours for RA
                    if is_ra:
                        name = (col_name or '').lower()
                        if ('hms' in name) or ('hour' in name):
                            return v * 15.0
                    return v
            except Exception:
                return float('nan')
            return float('nan')

        for out_i, idx in enumerate(page_indices):
            row = table[idx]

            def _to_py(v):
                try:
                    # numpy scalar → python
                    if hasattr(v, "item"):
                        return v.item()
                    # bytes -> str
                    if isinstance(v, (bytes, bytearray)):
                        return v.decode("utf-8", errors="ignore")
                    return v
                except Exception:
                    return None

            if ra_col_detected is not None:
                try:
                    ra_val = _to_py(row[ra_col_detected])
                    ra_array[out_i] = float(_normalize_coord(ra_val, True, ra_col_detected))
                except Exception:
                    pass
            if dec_col_detected is not None:
                try:
                    dec_val = _to_py(row[dec_col_detected])
                    dec_array[out_i] = float(_normalize_coord(dec_val, False, dec_col_detected))
                except Exception:
                    pass
            if radius_col is not None:
                try:
                    radius_array[out_i] = float(_to_py(row[radius_col]))
                except Exception:
                    pass

            # Build metadata for this row
            # Either the requested subset, or all non-core columns
            cols_iter = requested_cols if requested_cols is not None else table.colnames
            md = {}
            for c in cols_iter:
                if c in (ra_col_detected, dec_col_detected, radius_col):
                    continue
                if c in numeric_fields:
                    continue
                md[c] = _to_py(row[c])
            metadata_list.append(md)

        # If RA/DEC are still missing or non-finite, attempt a fallback from metadata columns (case-insensitive)
        try:
            ra_any_finite = np.isfinite(ra_array).any()
            dec_any_finite = np.isfinite(dec_array).any()
        except Exception:
            ra_any_finite = True
            dec_any_finite = True
        if not ra_any_finite or not dec_any_finite:
            # Inspect first metadata dict to detect candidate keys
            cand_ra = RA_COLUMN_NAMES
            cand_dec = DEC_COLUMN_NAMES
            ra_key = None
            dec_key = None
            if len(metadata_list) > 0 and isinstance(metadata_list[0], dict):
                lower_map = {k.lower(): k for k in metadata_list[0].keys()}
                for c in cand_ra:
                    if c.lower() in lower_map:
                        ra_key = lower_map[c.lower()]
                        break
                for c in cand_dec:
                    if c.lower() in lower_map:
                        dec_key = lower_map[c.lower()]
                        break
            # Fill from metadata if keys found
            if (not ra_any_finite and ra_key) or (not dec_any_finite and dec_key):
                for i_md, md in enumerate(metadata_list):
                    if not ra_any_finite and ra_key in md:
                        val = md.get(ra_key)
                        nv = _normalize_coord(val, True, ra_key)
                        if np.isfinite(nv):
                            ra_array[i_md] = float(nv)
                    if not dec_any_finite and dec_key in md:
                        val = md.get(dec_key)
                        nv = _normalize_coord(val, False, dec_key)
                        if np.isfinite(nv):
                            dec_array[i_md] = float(nv)
                    # Debug first few rows
                    if i_md < 3:
                        try:
                            logger.info(f"[catalog-binary-raw] row {i_md} meta RA '{ra_key}'='{md.get(ra_key, None)}' DEC '{dec_key}'='{md.get(dec_key, None)}' -> RAdeg={ra_array[i_md]:.6f} DECdeg={dec_array[i_md]:.6f}")
                        except Exception:
                            pass
                try:
                    ra_any_finite = np.isfinite(ra_array).any()
                    dec_any_finite = np.isfinite(dec_array).any()
                except Exception:
                    pass

        # 5) Boolean columns for UI (computed once, cached with table)
        boolean_columns = []
        if len(table) > 0:
            for col_name in table.colnames:
                col = table[col_name]
                dt = getattr(col, "dtype", None)
                if dt is None:
                    continue
                if dt.kind == 'b':
                    boolean_columns.append(col_name)
                elif dt.kind in ('i', 'u'):
                    try:
                        unique_vals = np.unique(col[:min(len(col), 100)])
                        if np.all(np.isin(unique_vals, [0, 1])):
                            boolean_columns.append(col_name)
                    except Exception:
                        pass
                elif dt.kind in ('S', 'U'):
                    try:
                        sample_vals = np.char.lower(col[:10].astype(str))
                        tf_vals = ['true', 'false', 't', 'f', 'yes', 'no', 'y', 'n', '1', '0']
                        if np.any(np.isin(sample_vals, tf_vals)):
                            boolean_columns.append(col_name)
                    except Exception:
                        pass

        # 6) Header + page
        header = {
            "version": 1,
            "catalog_name": catalog_name,
            "boolean_columns": boolean_columns,
            "num_records": int(end_idx - start_idx),
            "pagination": {
                "page": page,
                "limit": limit,
                "total_items": int(total_filtered),
                "total_pages": (int(total_filtered) + limit - 1) // limit,
                "has_next": end_idx < int(total_filtered),
                "has_prev": page > 1
            },
            "field_info": {
                "ra": {"dtype": "float64", "offset": 0},
                "dec": {"dtype": "float64", "offset": 8},
                "x_pixels": {"dtype": "float32", "offset": 16},
                "y_pixels": {"dtype": "float32", "offset": 20},
                "radius_pixels": {"dtype": "float32", "offset": 24},
                "metadata": {"dtype": "json", "offset": 28}
            },
            "record_size": 28,
            "column_names": list(table.colnames if requested_cols is None else requested_cols),
            "column_units": _catalog_column_units_map(table),
        }

        buf = BytesIO()
        header_json = json.dumps(header).encode('utf-8')
        buf.write(struct.pack('<I', len(header_json)))
        buf.write(header_json)

        # 7) Write page records
        for i in range(end_idx - start_idx):
            buf.write(struct.pack('<d', float(ra_array[i])))
            buf.write(struct.pack('<d', float(dec_array[i])))
            buf.write(struct.pack('<f', float(x_array[i])))
            buf.write(struct.pack('<f', float(y_array[i])))
            buf.write(struct.pack('<f', float(radius_array[i])))
            safe_md = {k: sanitize(v) for k, v in metadata_list[i].items()}
            meta_json = json.dumps(safe_md, separators=(',', ':'), allow_nan=False).encode('utf-8')
            buf.write(struct.pack('<I', len(meta_json)))
            buf.write(meta_json)

        binary_data = buf.getvalue()

        # 8) gzip if large
        accept_encoding = request.headers.get('accept-encoding', '')
        if 'gzip' in accept_encoding and len(binary_data) > 5000:
            gz_buf = BytesIO()
            with gzip.GzipFile(fileobj=gz_buf, mode='wb', compresslevel=6) as gz:
                gz.write(binary_data)
            binary_data = gz_buf.getvalue()
            return Response(
                content=binary_data,
                media_type="application/octet-stream",
                headers={"Content-Encoding": "gzip", "X-Catalog-Format": "binary-v1-raw"}
            )

        return Response(content=binary_data, media_type="application/octet-stream",
                        headers={"X-Catalog-Format": "binary-v1-raw"})
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in catalog_binary_raw: {e}", exc_info=True)
        return JSONResponse(status_code=500, content={"error": str(e)})

@app.get("/catalog-binary/{catalog_name:path}")
async def catalog_binary(
    request: Request,
    catalog_name: str,
    prevent_auto_load: bool = Query(False),
    page: int = Query(1, ge=1, description="Page number (1-based)"),
    limit: int = Query(1e07, ge=1, le=1e08, description="Items per page"),
    search: Optional[str] = Query(None, description="Search term for filtering"),
    sort_by: Optional[str] = Query(None, description="Column to sort by"),
    sort_order: str = Query("asc", regex="^(asc|desc)$", description="Sort order"),
    columns: Optional[str] = Query(None, description="Comma-separated list of columns to return"),
    filters: Optional[str] = Query(None, description="JSON string of column filters"),
    stats: bool = Query(False, description="Include column statistics"),
    ra_col: Optional[str] = Query(None, description="Override RA column name"),
    dec_col: Optional[str] = Query(None, description="Override DEC column name"),
    size_col: Optional[str] = Query(None, description="Override size/radius column name"),
    size_unit: Optional[str] = Query(None, description="Optional unit for size_col (pixels|arcsec|deg|rad). If omitted, uses FITS column unit when available; otherwise assumes pixels (except common angular columns like bmaj/bmin/fwhm)."),
):
    """
    Return catalog data in binary format for faster transfer.
    
    Binary format structure:
    - Header (JSON metadata as UTF-8 bytes, length prefixed)
    - Data section with fixed-size records
    """
    catalogs_dir = Path(CATALOGS_DIRECTORY)
    # Resolve uploaded paths as well (e.g., files/uploads/...) like /catalog-columns
    try:
        base_dir = Path(".").resolve()
        direct = base_dir / catalog_name
        in_catalogs = base_dir / CATALOGS_DIRECTORY / catalog_name
        in_files = base_dir / FILES_DIRECTORY / catalog_name
        in_uploads = base_dir / UPLOADS_DIRECTORY / catalog_name
        if direct.is_file():
            # load_catalog_data below expects a full path string; we still need table for boolean columns
            catalogs_dir = base_dir
        elif in_catalogs.is_file():
            catalogs_dir = base_dir / CATALOGS_DIRECTORY
        elif in_uploads.is_file():
            catalogs_dir = base_dir / UPLOADS_DIRECTORY
        elif in_files.is_file():
            catalogs_dir = base_dir / FILES_DIRECTORY
    except Exception:
        pass
    try:
        catalog_table = get_astropy_table_from_catalog(catalog_name, catalogs_dir)
        if catalog_table is None:
            raise HTTPException(status_code=404, detail=f"Could not load catalog '{catalog_name}'.")
        column_units_for_header = _catalog_column_units_map(catalog_table)

        # Extract boolean columns (same logic as before)
        boolean_columns = []
        if len(catalog_table) > 0:
            for col_name in catalog_table.colnames:
                col = catalog_table[col_name]
                if col.dtype.kind == 'b':
                    boolean_columns.append(col_name)
                elif col.dtype.kind in ('i', 'u'):
                    unique_vals = np.unique(col[:min(len(col), 100)])
                    if np.all(np.isin(unique_vals, [0, 1])):
                        boolean_columns.append(col_name)
                elif col.dtype.kind in ('S', 'U'):
                    try:
                        sample_vals = np.char.lower(col[:10].astype(str))
                        true_false_vals = ['true', 'false', 't', 'f', 'yes', 'no', 'y', 'n', '1', '0']
                        if np.any(np.isin(sample_vals, true_false_vals)):
                            boolean_columns.append(col_name)
                    except (TypeError, ValueError):
                        continue

        if prevent_auto_load:
            return JSONResponse(content={"boolean_columns": boolean_columns})

        # Load and process catalog data (use session-aware request to access current WCS/file)
        # Debug incoming query
        try:
            print(f"[catalog_binary] URL: {str(request.url)}")
            print(f"[catalog_binary] Query params: {dict(request.query_params)}")
            try:
                hdr = request.headers
                print(f"[catalog_binary] Header overrides: X-RA-Col={hdr.get('x-ra-col')} X-DEC-Col={hdr.get('x-dec-col')} X-Size-Col={hdr.get('x-size-col')}")
                try:
                    # Print a compact view of header keys for debugging
                    hk = list(hdr.keys())
                    print(f"[catalog_binary] Header keys: {hk[:15]}{' ...' if len(hk)>15 else ''}")
                except Exception:
                    pass
                # Also print raw ASGI headers for verification
                try:
                    raw_headers = request.scope.get('headers') or []
                    sample = [(k.decode('latin1'), v.decode('latin1')) for k, v in raw_headers[:10]]
                    print(f"[catalog_binary] Raw headers sample: {sample}")
                except Exception:
                    pass
            except Exception:
                pass
        except Exception:
            pass

        # FAST PATH (no caching): avoid building full per-row dicts for the entire catalog.
        # The old code called `load_catalog_data()` which:
        # - loops over ALL rows in Python
        # - converts WCS for ALL rows
        # - attaches ALL catalog columns to each row object
        # Then later paginates. For large catalogs this is extremely slow.
        #
        # Here we keep the exact same binary response format, but we:
        # - compute RA/Dec->pixel in vectorized numpy for all rows
        # - filter in-bounds
        # - only build per-row metadata JSON for the returned page rows (<= limit)
        use_fast_path = (search is None and filters is None and (sort_by is None or sort_by in ('ra', 'dec')))
        catalog_data = None  # only used by slow fallback
        fast_result = None
        if use_fast_path:
            try:
                # Resolve session-scoped viewer state
                session = getattr(request.state, "session", None)
                session_data = session.data if session is not None else None
                fits_file = (session_data.get("current_fits_file") if session_data else getattr(app.state, "current_fits_file", None))
                hdu_index = int(session_data.get("current_hdu_index", 0) if session_data else getattr(app.state, "current_hdu_index", 0))
                rgb_frame = None
                rgb_generator = _get_rgb_generator(session_data, create=False) if session_data is not None else None
                if rgb_generator is not None:
                    try:
                        rgb_frame = rgb_generator._rgb_frame()
                    except Exception:
                        rgb_frame = None
                if rgb_frame is not None and rgb_frame.get("base") is not None:
                    base = rgb_frame["base"]
                    image_wcs = getattr(base, "wcs", None)
                    image_height = int(rgb_frame.get("height") or base.height)
                    image_width = int(rgb_frame.get("width") or base.width)
                    flip_y = False
                    try:
                        base_meta = rgb_generator.channel_meta.get(rgb_frame.get("base_channel")) or {}
                        if base_meta.get("filepath"):
                            fits_file = str(_resolve_browser_fits_path(base_meta.get("filepath")))
                            hdu_index = int(base_meta.get("hdu", getattr(base, "hdu_index", 0)))
                    except Exception:
                        pass
                if not fits_file and not (rgb_frame is not None and rgb_frame.get("base") is not None):
                    fast_result = {"error": "No FITS file currently selected", "records": [], "total": 0, "pagination": (page, limit)}
                else:
                    if not (rgb_frame is not None and rgb_frame.get("base") is not None):
                        # Build image WCS and dimensions without touching image data
                        image_wcs = (session_data.get("current_wcs_object") if session_data else getattr(app.state, "current_wcs_object", None))
                        image_height = None
                        image_width = None
                        flip_y = False
                        with fits.open(fits_file) as hdul:
                            if not (0 <= hdu_index < len(hdul)):
                                hdu_index = 0
                            image_hdu = hdul[hdu_index]
                            # header-only image HDU test
                            def _is_image_hdu(h) -> bool:
                                try:
                                    hdr = getattr(h, 'header', None)
                                    if hdr is None:
                                        return False
                                    naxis = int(hdr.get('NAXIS', 0) or 0)
                                    if naxis < 2:
                                        return False
                                    n1 = hdr.get('NAXIS1', None)
                                    n2 = hdr.get('NAXIS2', None)
                                    return (n1 is not None and n2 is not None and int(n1) > 0 and int(n2) > 0)
                                except Exception:
                                    return False
                            if not _is_image_hdu(image_hdu):
                                image_hdu = next((h for h in hdul if _is_image_hdu(h)), None)
                            if image_hdu is None:
                                fast_result = {"error": "No image HDU found in current FITS file", "records": [], "total": 0, "pagination": (page, limit)}
                            else:
                                fy, _, _ = analyze_wcs_orientation(image_hdu.header, None)
                                flip_y = bool(fy)
                                image_height = int(image_hdu.header.get('NAXIS2', 0))
                                image_width = int(image_hdu.header.get('NAXIS1', 0))
                                if image_wcs is None:
                                    try:
                                        wcs_header = _prepare_jwst_header_for_wcs(image_hdu.header)
                                    except Exception:
                                        wcs_header = image_hdu.header
                                    image_wcs = WCS(wcs_header)
                        try:
                            if image_wcs is not None:
                                if hasattr(image_wcs, 'celestial'):
                                    image_wcs = image_wcs.celestial
                                else:
                                    image_wcs = image_wcs.sub(['celestial'])
                        except Exception:
                            pass

                    # Require numeric RA/Dec columns for fast path (otherwise fall back to slow path)
                    if ra_col is None or dec_col is None:
                        use_fast_path = False
                    elif ra_col not in catalog_table.colnames or dec_col not in catalog_table.colnames:
                        use_fast_path = False
                    else:
                        ra_col_data = catalog_table[ra_col]
                        dec_col_data = catalog_table[dec_col]
                        # Numeric-only fast path
                        if ra_col_data.dtype.kind not in ('i', 'u', 'f') or dec_col_data.dtype.kind not in ('i', 'u', 'f'):
                            use_fast_path = False
                        else:
                            ra_deg = np.array(ra_col_data, dtype=float)
                            dec_deg = np.array(dec_col_data, dtype=float)
                            # Convert negative RA to [0,360) for consistency (catalogs often 0..360)
                            ra_deg = np.mod(ra_deg, 360.0)
                            # Radius pixels (supports size_col in angular units via image WCS pixel scale)
                            arcsec_per_pixel = None
                            try:
                                if image_wcs is not None and getattr(image_wcs, "has_celestial", False):
                                    arcsec_per_pixel = float(_compute_arcsec_per_pixel(image_wcs))
                                    if not np.isfinite(arcsec_per_pixel) or arcsec_per_pixel <= 0:
                                        arcsec_per_pixel = None
                            except Exception:
                                arcsec_per_pixel = None
                            if size_col and (size_col in catalog_table.colnames):
                                try:
                                    raw_size = np.array(catalog_table[size_col], dtype=float)

                                    # Decide size unit
                                    inferred_unit = (size_unit or "").strip().lower()
                                    if inferred_unit in ("pix", "pixel", "pixels", "px"):
                                        size_arcsec = None
                                    elif inferred_unit in ("arcsec", "arcsecs", "arcsecond", "arcseconds", "asec", "\""):
                                        size_arcsec = raw_size
                                    elif inferred_unit in ("deg", "degree", "degrees"):
                                        size_arcsec = raw_size * 3600.0
                                    elif inferred_unit in ("rad", "radian", "radians"):
                                        size_arcsec = raw_size * (180.0 / np.pi) * 3600.0
                                    else:
                                        # Try FITS/astropy column unit first
                                        size_arcsec = None
                                        try:
                                            from astropy import units as u
                                            col_unit = getattr(catalog_table[size_col], "unit", None)
                                            if col_unit is not None and str(col_unit).strip() != "":
                                                unit_obj = u.Unit(str(col_unit))
                                                if unit_obj.is_equivalent(u.arcsec):
                                                    size_arcsec = (raw_size * unit_obj).to_value(u.arcsec)
                                                elif unit_obj.is_equivalent(u.deg):
                                                    size_arcsec = (raw_size * unit_obj).to_value(u.deg) * 3600.0
                                                elif unit_obj.is_equivalent(u.rad):
                                                    size_arcsec = (raw_size * unit_obj).to_value(u.rad) * (180.0 / np.pi) * 3600.0
                                        except Exception:
                                            size_arcsec = None

                                        # Heuristic fallback for common angular columns when unit is missing
                                        if size_arcsec is None:
                                            if (size_col or "").strip().lower() in (
                                                "bmaj", "bmin", "fwhm", "major", "minor", "maj", "min"
                                            ):
                                                size_arcsec = raw_size

                                    if size_arcsec is not None and arcsec_per_pixel is not None:
                                        radius_px = np.array(size_arcsec, dtype=float) / max(arcsec_per_pixel, 1e-12)
                                    else:
                                        radius_px = raw_size

                                    radius_px = np.where(np.isfinite(radius_px) & (radius_px > 0), radius_px, 5.0).astype(np.float32)
                                except Exception:
                                    radius_px = np.full(len(catalog_table), 5.0, dtype=np.float32)
                            elif size_col:
                                # Support constant radii passed as `size_col=10` (common deep-link use)
                                # when the catalog does not have a column literally named "10".
                                try:
                                    const_r = float(str(size_col).strip())
                                    if np.isfinite(const_r) and const_r > 0:
                                        unit_txt = (size_unit or "").strip().lower()
                                        # For constant sizes, interpret unit via size_unit:
                                        # - pixels/px => pixels
                                        # - arcsec/deg/rad => angular converted using WCS scale
                                        if unit_txt in ("arcsec", "arcsecs", "arcsecond", "arcseconds", "asec", "\""):
                                            if arcsec_per_pixel is not None:
                                                const_r = float(const_r) / max(float(arcsec_per_pixel), 1e-12)
                                        elif unit_txt in ("deg", "degree", "degrees"):
                                            if arcsec_per_pixel is not None:
                                                const_r = (float(const_r) * 3600.0) / max(float(arcsec_per_pixel), 1e-12)
                                        elif unit_txt in ("rad", "radian", "radians"):
                                            if arcsec_per_pixel is not None:
                                                const_r = (float(const_r) * (180.0 / np.pi) * 3600.0) / max(float(arcsec_per_pixel), 1e-12)
                                        # else: treat as pixels by default
                                        radius_px = np.full(len(catalog_table), float(const_r), dtype=np.float32)
                                    else:
                                        radius_px = np.full(len(catalog_table), 5.0, dtype=np.float32)
                                except Exception:
                                    radius_px = np.full(len(catalog_table), 5.0, dtype=np.float32)
                            else:
                                radius_px = np.full(len(catalog_table), 5.0, dtype=np.float32)

                            if image_wcs is None or not getattr(image_wcs, 'has_celestial', False) or not (image_width and image_height):
                                use_fast_path = False
                            else:
                                if rgb_frame is not None and rgb_frame.get("base") is not None and rgb_generator is not None:
                                    base = rgb_frame["base"]
                                    x_wcs, y_wcs = image_wcs.all_world2pix(ra_deg, dec_deg, 0)
                                    base_x, base_y = rgb_generator._wcs_to_display_pixels(base, x_wcs, y_wcs)
                                    x_pix = np.array(base_x, dtype=float) - float(rgb_frame.get("offset_x", 0.0))
                                    y_pix = np.array(base_y, dtype=float) - float(rgb_frame.get("offset_y", 0.0))
                                else:
                                    x_pix, y_pix = image_wcs.all_world2pix(ra_deg, dec_deg, 0)
                                    x_pix = np.array(x_pix, dtype=float)
                                    y_pix = np.array(y_pix, dtype=float)
                                    if flip_y and image_height is not None:
                                        y_pix = (float(image_height) - y_pix - 1.0)
                                # In-bounds mask
                                inb = (
                                    np.isfinite(x_pix) & np.isfinite(y_pix) &
                                    (x_pix >= 0.0) & (y_pix >= 0.0) &
                                    (x_pix < float(image_width)) & (y_pix < float(image_height))
                                )
                                idx_all = np.nonzero(inb)[0]
                                total_filtered = int(idx_all.size)

                                # Optional sort by RA/Dec (numeric only)
                                if sort_by == 'ra':
                                    order = np.argsort(ra_deg[idx_all])
                                    if sort_order == 'desc':
                                        order = order[::-1]
                                    idx_all = idx_all[order]
                                elif sort_by == 'dec':
                                    order = np.argsort(dec_deg[idx_all])
                                    if sort_order == 'desc':
                                        order = order[::-1]
                                    idx_all = idx_all[order]

                                start_idx = (page - 1) * limit
                                end_idx = min(start_idx + limit, total_filtered)
                                idx_page = idx_all[start_idx:end_idx]

                                # Prepare header
                                requested_cols = None
                                if columns:
                                    requested_cols = [c.strip() for c in columns.split(',') if c.strip()]
                                colnames_for_meta = list(catalog_table.colnames if requested_cols is None else [c for c in requested_cols if c in catalog_table.colnames])

                                # Build metadata only for returned page rows.
                                # IMPORTANT: keep this minimal for speed. Full row properties are fetched on-demand
                                # via `/source-properties/?row_index=...`.
                                metadata_list = []
                                for ridx in idx_page:
                                    md = {"__row_index": int(ridx)}
                                    # If caller explicitly requested columns, include only those values.
                                    if columns:
                                        for cname in colnames_for_meta:
                                            try:
                                                v = _to_py(catalog_table[cname][int(ridx)])
                                                if isinstance(v, float) and (np.isnan(v) or np.isinf(v)):
                                                    v = None
                                                md[cname] = v
                                            except Exception:
                                                continue
                                    metadata_list.append(md)

                                fast_result = {
                                    "idx_page": idx_page,
                                    "total_filtered": total_filtered,
                                    "pagination": {
                                        "page": page,
                                        "limit": limit,
                                        "total_items": total_filtered,
                                        "total_pages": (total_filtered + limit - 1) // limit,
                                        "has_next": end_idx < total_filtered,
                                        "has_prev": page > 1,
                                    },
                                    "ra_page": ra_deg[idx_page].astype(np.float64, copy=False),
                                    "dec_page": dec_deg[idx_page].astype(np.float64, copy=False),
                                    "x_page": (x_pix[idx_page] + 1.0).astype(np.float32, copy=False),
                                    "y_page": (y_pix[idx_page] + 1.0).astype(np.float32, copy=False),
                                    "r_page": radius_px[idx_page].astype(np.float32, copy=False),
                                    "metadata_list": metadata_list,
                                    "column_names": colnames_for_meta,
                                }
            except Exception as e_fast:
                # Fallback to slow path on any error
                try:
                    logger.warning(f"[catalog-binary] fast path failed, falling back. err={e_fast}")
                except Exception:
                    pass
                use_fast_path = False

        if not use_fast_path:
            # Slow fallback: keep legacy behavior for advanced search/filters or non-numeric RA/Dec columns.
            full_path = (Path(str(catalogs_dir)) / catalog_name)
            loop = asyncio.get_running_loop()
            catalog_data = await loop.run_in_executor(
                None,
                lambda: load_catalog_data(str(full_path), request=request)
            )
            if not catalog_data:
                logger.warning(f"/catalog-binary: No in-bounds objects for {catalog_name}; returning empty result")
                catalog_data = []

        # Fast mode can remain enabled while still not producing a usable row payload
        # (for example, RGB/session state may not expose a current image WCS yet). In
        # that case, explicitly fall back before the legacy serializer touches
        # catalog_data. This prevents len(None) 500s and lets the frontend draw the
        # catalog using the raw/legacy path.
        if not (use_fast_path and fast_result and 'ra_page' in fast_result):
            use_fast_path = False
            if catalog_data is None:
                full_path = (Path(str(catalogs_dir)) / catalog_name)
                loop = asyncio.get_running_loop()
                catalog_data = await loop.run_in_executor(
                    None,
                    lambda: load_catalog_data(str(full_path), request=request)
                )
                if not catalog_data:
                    logger.warning(f"/catalog-binary: No in-bounds objects for {catalog_name}; returning empty result")
                    catalog_data = []

        # Prepare binary data (same on both paths)
        binary_buffer = BytesIO()

        if use_fast_path and fast_result and 'ra_page' in fast_result:
            ra_page = fast_result["ra_page"]
            dec_page = fast_result["dec_page"]
            x_page = fast_result["x_page"]
            y_page = fast_result["y_page"]
            r_page = fast_result["r_page"]
            metadata_list = fast_result["metadata_list"]
            pagination_obj = fast_result["pagination"]
            colnames_for_meta = fast_result.get("column_names") or list(catalog_table.colnames)

            header = {
                "version": 1,
                "catalog_name": catalog_name,
                "boolean_columns": boolean_columns,
                "num_records": int(len(ra_page)),
                "pagination": pagination_obj,
                "field_info": {
                    "ra": {"dtype": "float64", "offset": 0},
                    "dec": {"dtype": "float64", "offset": 8},
                    "x_pixels": {"dtype": "float32", "offset": 16},
                    "y_pixels": {"dtype": "float32", "offset": 20},
                    "radius_pixels": {"dtype": "float32", "offset": 24},
                    "metadata": {"dtype": "json", "offset": 28}
                },
                "record_size": 28,
                "column_names": colnames_for_meta,
                "column_units": column_units_for_header,
            }
            header_json = json.dumps(header).encode('utf-8')
            binary_buffer.write(struct.pack('<I', len(header_json)))
            binary_buffer.write(header_json)

            for i in range(len(ra_page)):
                binary_buffer.write(struct.pack('<d', float(ra_page[i])))
                binary_buffer.write(struct.pack('<d', float(dec_page[i])))
                binary_buffer.write(struct.pack('<f', float(x_page[i])))
                binary_buffer.write(struct.pack('<f', float(y_page[i])))
                binary_buffer.write(struct.pack('<f', float(r_page[i])))
                meta_json = json.dumps(metadata_list[i], separators=(',', ':'), allow_nan=False).encode('utf-8')
                binary_buffer.write(struct.pack('<I', len(meta_json)))
                binary_buffer.write(meta_json)
        else:
            # Legacy slow path below (kept for search/filters/non-numeric coords)
            # Convert to numpy arrays for efficient processing
            numeric_fields = ['ra', 'dec', 'x_pixels', 'y_pixels', 'radius_pixels']
            num_items = len(catalog_data)
            ra_array = np.zeros(num_items, dtype=np.float64)
            dec_array = np.zeros(num_items, dtype=np.float64)
            x_array = np.zeros(num_items, dtype=np.float32)
            y_array = np.zeros(num_items, dtype=np.float32)
            radius_array = np.zeros(num_items, dtype=np.float32)
            metadata_list = []

            def _parse_sexagesimal(s: str, is_ra: bool) -> float:
                try:
                    parts = str(s).strip().split(':')
                    if len(parts) < 2:
                        return float('nan')
                    a0 = float(parts[0]); a1 = float(parts[1] or 0); a2 = float(parts[2] or 0)
                    sign = -1.0 if a0 < 0 else 1.0
                    a0 = abs(a0)
                    val = a0 + a1/60.0 + a2/3600.0
                    if is_ra:
                        return sign * val * 15.0
                    return sign * val
                except Exception:
                    return float('nan')

            def _get_ci(d: dict, candidates) -> tuple:
                if not isinstance(d, dict):
                    return (None, None)
                lower_map = {k.lower(): k for k in d.keys()}
                for c in candidates:
                    k = lower_map.get(c.lower())
                    if k is not None:
                        return (k, d[k])
                return (None, None)

            def _normalize_coord(val, is_ra: bool, col_name: str = None) -> float:
                try:
                    if isinstance(val, str):
                        out = _parse_sexagesimal(val, is_ra)
                        if np.isfinite(out):
                            return out
                        val = float(val)
                    if isinstance(val, (int, float, np.number)):
                        v = float(val)
                        if not np.isfinite(v):
                            return float('nan')
                        if abs(v) <= (2*np.pi + 1e-6):
                            return v * (180.0/np.pi)
                        if is_ra:
                            name = (col_name or '').lower()
                            if ('hms' in name) or ('hour' in name):
                                return v * 15.0
                        return v
                except Exception:
                    return float('nan')
                return float('nan')

            for i, item in enumerate(catalog_data):
                ra_val = item.get('ra', None)
                dec_val = item.get('dec', None)
                if not isinstance(ra_val, (int, float)) or not np.isfinite(float(ra_val)) or float(ra_val) == 0.0:
                    k, v = _get_ci(item, RA_COLUMN_NAMES)
                    if k is not None:
                        ra_val = _normalize_coord(v, True, k)
                else:
                    ra_val = _normalize_coord(ra_val, True, 'ra')
                if not isinstance(dec_val, (int, float)) or not np.isfinite(float(dec_val)) or float(dec_val) == 0.0:
                    k, v = _get_ci(item, DEC_COLUMN_NAMES)
                    if k is not None:
                        dec_val = _normalize_coord(v, False, k)
                else:
                    dec_val = _normalize_coord(dec_val, False, 'dec')

                ra_array[i] = float(ra_val) if np.isfinite(ra_val) else 0.0
                dec_array[i] = float(dec_val) if np.isfinite(dec_val) else 0.0
                x_array[i] = item.get('x_pixels', 0.0)
                y_array[i] = item.get('y_pixels', 0.0)
                radius_array[i] = item.get('radius_pixels', 5.0)
                metadata = {k: v for k, v in item.items() if k not in numeric_fields}
                metadata_list.append(metadata)

            mask = np.ones(num_items, dtype=bool)
            if search:
                search_lower = search.lower()
                for i, meta in enumerate(metadata_list):
                    if not any(search_lower in str(v).lower() for v in meta.values()):
                        mask[i] = False
            if filters:
                try:
                    _ = json.loads(filters)
                except json.JSONDecodeError:
                    pass
            filtered_indices = np.where(mask)[0]
            if sort_by:
                if sort_by == 'ra':
                    sort_indices = np.argsort(ra_array[filtered_indices])
                elif sort_by == 'dec':
                    sort_indices = np.argsort(dec_array[filtered_indices])
                else:
                    sort_values = []
                    for idx in filtered_indices:
                        val = metadata_list[idx].get(sort_by, 0)
                        try:
                            sort_values.append(float(val))
                        except (ValueError, TypeError):
                            sort_values.append(0)
                    sort_indices = np.argsort(sort_values)
                if sort_order == 'desc':
                    sort_indices = sort_indices[::-1]
                filtered_indices = filtered_indices[sort_indices]

            total_filtered = len(filtered_indices)
            start_idx = (page - 1) * limit
            end_idx = min(start_idx + limit, total_filtered)
            page_indices = filtered_indices[start_idx:end_idx]

            header = {
                "version": 1,
                "catalog_name": catalog_name,
                "boolean_columns": boolean_columns,
                "num_records": len(page_indices),
                "pagination": {
                    "page": page,
                    "limit": limit,
                    "total_items": total_filtered,
                    "total_pages": (total_filtered + limit - 1) // limit,
                    "has_next": end_idx < total_filtered,
                    "has_prev": page > 1
                },
                "field_info": {
                    "ra": {"dtype": "float64", "offset": 0},
                    "dec": {"dtype": "float64", "offset": 8},
                    "x_pixels": {"dtype": "float32", "offset": 16},
                    "y_pixels": {"dtype": "float32", "offset": 20},
                    "radius_pixels": {"dtype": "float32", "offset": 24},
                    "metadata": {"dtype": "json", "offset": 28}
                },
                "record_size": 28,
                "column_units": column_units_for_header,
            }
            header_json = json.dumps(header).encode('utf-8')
            binary_buffer.write(struct.pack('<I', len(header_json)))
            binary_buffer.write(header_json)

            for idx in page_indices:
                binary_buffer.write(struct.pack('<d', float(ra_array[idx])))
                binary_buffer.write(struct.pack('<d', float(dec_array[idx])))
                binary_buffer.write(struct.pack('<f', float(x_array[idx])))
                binary_buffer.write(struct.pack('<f', float(y_array[idx])))
                binary_buffer.write(struct.pack('<f', float(radius_array[idx])))
                meta_json = json.dumps(metadata_list[idx]).encode('utf-8')
                binary_buffer.write(struct.pack('<I', len(meta_json)))
                binary_buffer.write(meta_json)
        
        # Get binary data
        binary_data = binary_buffer.getvalue()
        catalog_path_header = "fast" if (use_fast_path and fast_result and 'ra_page' in fast_result) else "slow"
        try:
            logger.info(
                "[catalog-binary] response path=%s records=%s bytes=%s catalog=%s",
                catalog_path_header,
                (len(fast_result["ra_page"]) if catalog_path_header == "fast" else len(catalog_data or [])),
                len(binary_data),
                catalog_name,
            )
        except Exception:
            pass
        
        # Compress if client accepts gzip and data is large
        accept_encoding = request.headers.get('accept-encoding', '')
        if 'gzip' in accept_encoding and len(binary_data) > 5000:
            compressed_buffer = BytesIO()
            with gzip.GzipFile(fileobj=compressed_buffer, mode='wb', compresslevel=6) as gz:
                gz.write(binary_data)
            binary_data = compressed_buffer.getvalue()
            
            return Response(
                content=binary_data,
                media_type="application/octet-stream",
                headers={
                    "Content-Encoding": "gzip",
                    "X-Catalog-Format": "binary-v1",
                    "X-Catalog-Path": catalog_path_header,
                }
            )
        
        return Response(
            content=binary_data,
            media_type="application/octet-stream",
            headers={
                "X-Catalog-Format": "binary-v1",
                "X-Catalog-Path": catalog_path_header,
            }
        )
        
    except Exception as e:
        logger.error(f"Error in catalog_binary: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error processing catalog: {str(e)}")
        
        
             
@app.get("/catalog-with-flags/{catalog_name:path}")
async def catalog_with_flags(
    request: Request,
    catalog_name: str, 
    prevent_auto_load: bool = Query(False),
    page: int = Query(1, ge=1, description="Page number (1-based)"),
    limit: int = Query(1e06, ge=1, le=1e07, description="Items per page"),
    search: Optional[str] = Query(None, description="Search term for filtering"),
    sort_by: Optional[str] = Query(None, description="Column to sort by"),
    sort_order: str = Query("asc", regex="^(asc|desc)$", description="Sort order"),
    columns: Optional[str] = Query(None, description="Comma-separated list of columns to return"),
    filters: Optional[str] = Query(None, description="JSON string of column filters"),
    stats: bool = Query(False, description="Include column statistics"),
    ra_col: Optional[str] = Query(None, description="Override RA column name"),
    dec_col: Optional[str] = Query(None, description="Override DEC column name"),
    size_col: Optional[str] = Query(None, description="Override size/radius column name")
):
    """
    Return catalog data with advanced filtering, pagination, and TopCat-like features (session-scoped).
    """
    catalogs_dir = Path(CATALOGS_DIRECTORY)
    # Normalize the catalog name: in the frontend we sometimes track catalogs as "catalogs/<file>".
    # This endpoint expects names relative to CATALOGS_DIRECTORY, so strip the redundant prefix.
    try:
        if isinstance(catalog_name, str):
            catalog_name = catalog_name.replace('\\', '/').lstrip('/')
            if catalog_name.startswith('catalogs/'):
                catalog_name = catalog_name[len('catalogs/'):]
    except Exception:
        pass
    try:
        catalog_table = get_astropy_table_from_catalog(catalog_name, catalogs_dir)
        if catalog_table is None:
            raise HTTPException(status_code=404, detail=f"Could not load catalog '{catalog_name}'.")

        boolean_columns = []
        if len(catalog_table) > 0:
            for col_name in catalog_table.colnames:
                col = catalog_table[col_name]
                if col.dtype.kind == 'b':
                    boolean_columns.append(col_name)
                elif col.dtype.kind in ('i', 'u'):
                    unique_vals = np.unique(col[:min(len(col), 100)])
                    if np.all(np.isin(unique_vals, [0, 1])):
                        boolean_columns.append(col_name)
                elif col.dtype.kind in ('S', 'U'):
                    try:
                        sample_vals = np.char.lower(col[:10].astype(str))
                        true_false_vals = ['true', 'false', 't', 'f', 'yes', 'no', 'y', 'n', '1', '0']
                        if np.any(np.isin(sample_vals, true_false_vals)):
                            boolean_columns.append(col_name)
                    except (TypeError, ValueError):
                        continue

        if prevent_auto_load:
            return JSONResponse(content={"boolean_columns": boolean_columns})

        # load_catalog_data reads overrides directly from request.query_params
        # Allow absolute or files/... paths
        path_arg = catalog_name
        try:
            base_dir = Path('.') .resolve()
            direct = base_dir / catalog_name
            if direct.is_file():
                path_arg = str(direct)
            else:
                path_arg = str((catalogs_dir / catalog_name))
        except Exception:
            path_arg = str((catalogs_dir / catalog_name))
        loop = asyncio.get_running_loop()
        catalog_data = await loop.run_in_executor(
            None,
            lambda: load_catalog_data(path_arg, request=request)
        )
        if not catalog_data:
            raise HTTPException(status_code=500, detail="Failed to process catalog. An image with WCS may be required for full data.")

        full_data = table_to_serializable(catalog_table)
        catalog_data_map = {f"{item['ra']:.6f}": item for item in catalog_data}
        for item in full_data:
            ra_key = f"{item.get('ra', ''):.6f}"
            if ra_key in catalog_data_map:
                item.update(catalog_data_map[ra_key])
        
        total_items = len(full_data)
        filtered_data = apply_advanced_filters(full_data, search, filters)
        filtered_total = len(filtered_data)
        
        if sort_by and filtered_data:
            filtered_data = apply_sorting(filtered_data, sort_by, sort_order)
        
        if columns and filtered_data:
            selected_columns = [col.strip() for col in columns.split(',')]
            available_columns = list(filtered_data[0].keys())
            valid_columns = [col for col in selected_columns if col in available_columns]
            if valid_columns:
                filtered_data = [{col: item.get(col) for col in valid_columns} for item in filtered_data]
        
        start_idx = (page - 1) * limit
        end_idx = start_idx + limit
        paginated_data = filtered_data[start_idx:end_idx]
        total_pages = (filtered_total + limit - 1) // limit
        
        response_data = {
            "catalog_data": paginated_data,
            "boolean_columns": boolean_columns,
            "pagination": {
                "page": page,
                "limit": limit,
                "total_items": filtered_total,
                "total_pages": total_pages,
                "has_next": page < total_pages,
                "has_prev": page > 1,
                "showing_start": start_idx + 1 if paginated_data else 0,
                "showing_end": min(end_idx, filtered_total)
            },
            "filters": {
                "search": search,
                "sort_by": sort_by,
                "sort_order": sort_order,
                "active_filters": filters
            },
            "message": f"Catalog loaded with flags (page {page} of {total_pages})"
        }
        
        response_size = len(json.dumps(response_data, separators=(',', ':')))
        accept_encoding = request.headers.get('accept-encoding', '')
        if 'gzip' in accept_encoding and response_size > 5000:
            return create_safe_compressed_response(response_data)
        
        return JSONResponse(content=response_data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error processing catalog with flags: {str(e)}")
def apply_advanced_filters(data: List[Dict], search: Optional[str], filters: Optional[str]) -> List[Dict]:
    """Apply search and advanced column filters to data."""
    filtered_data = data
    
    # Apply search filter
    if search:
        search_term = search.lower()
        filtered_data = []
        for item in data:
            if any(search_term in str(value).lower() for value in item.values()):
                filtered_data.append(item)
    
    # Apply advanced filters
    if filters:
        try:
            filter_dict = json.loads(filters)
            for column, filter_config in filter_dict.items():
                filtered_data = apply_column_filter(filtered_data, column, filter_config)
        except json.JSONDecodeError:
            logger.warning(f"Invalid filter JSON: {filters}")
    
    return filtered_data
def apply_column_filter(data: List[Dict], column: str, filter_config: Dict) -> List[Dict]:
    """Apply filter to a specific column."""
    if not data or column not in data[0]:
        return data
    
    filter_type = filter_config.get('type', 'contains')
    filter_value = filter_config.get('value')
    
    if filter_value is None:
        return data
    
    filtered = []
    for item in data:
        value = item.get(column)
        if value is None:
            continue
            
        try:
            if filter_type == 'contains':
                if str(filter_value).lower() in str(value).lower():
                    filtered.append(item)
            elif filter_type == 'equals':
                if str(value) == str(filter_value):
                    filtered.append(item)
            elif filter_type == 'greater_than':
                if float(value) > float(filter_value):
                    filtered.append(item)
            elif filter_type == 'less_than':
                if float(value) < float(filter_value):
                    filtered.append(item)
            elif filter_type == 'range':
                min_val = filter_config.get('min')
                max_val = filter_config.get('max')
                val = float(value)
                if (min_val is None or val >= float(min_val)) and \
                   (max_val is None or val <= float(max_val)):
                    filtered.append(item)
        except (ValueError, TypeError):
            continue
    
    return filtered


def apply_sorting(data: List[Dict], sort_by: str, sort_order: str) -> List[Dict]:
    """Apply sorting to data."""
    if not data or sort_by not in data[0]:
        return data
    
    try:
        # Try numeric sort first
        return sorted(
            data,
            key=lambda x: float(x.get(sort_by, 0)) if x.get(sort_by) is not None else 0,
            reverse=(sort_order == "desc")
        )
    except (ValueError, TypeError):
        # Fall back to string sort
        return sorted(
            data,
            key=lambda x: str(x.get(sort_by, "")),
            reverse=(sort_order == "desc")
        )


def calculate_column_stats(data: List[Dict]) -> Dict[str, Dict]:
    """Calculate basic statistics for each column."""
    if not data:
        return {}
    
    stats = {}
    columns = data[0].keys()
    
    for col in columns:
        values = [item.get(col) for item in data if item.get(col) is not None]
        if not values:
            continue
            
        col_stats = {"count": len(values)}
        
        # Try to calculate numeric stats
        try:
            numeric_values = [float(v) for v in values]
            col_stats.update({
                "min": min(numeric_values),
                "max": max(numeric_values),
                "mean": sum(numeric_values) / len(numeric_values),
                "type": "numeric"
            })
        except (ValueError, TypeError):
            # String/categorical stats
            unique_values = list(set(str(v) for v in values))
            col_stats.update({
                "unique_count": len(unique_values),
                "unique_values": unique_values[:10],  # First 10 unique values
                "type": "categorical"
            })
        
        stats[col] = col_stats
    
    return stats


def create_safe_compressed_response(data: Dict[Any, Any]) -> Response:
    """Create a properly compressed response that avoids content-length issues."""
    try:
        # Serialize to JSON with minimal separators
        json_str = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        json_bytes = json_str.encode('utf-8')
        
        # Compress the JSON
        compressed_data = gzip.compress(json_bytes)
        
        # Create response with proper headers - don't set Content-Length for gzip
        response = Response(
            content=compressed_data,
            media_type="application/json",
            headers={
                'Content-Encoding': 'gzip',
                'Vary': 'Accept-Encoding',
                'X-Original-Size': str(len(json_bytes)),
                'X-Compression-Ratio': f"{len(compressed_data) / len(json_bytes):.2f}"
            }
        )
        
        return response
        
    except Exception as e:
        logger.warning(f"Compression failed: {e}, falling back to uncompressed")
        return JSONResponse(content=data)
@app.get("/catalog-metadata/{catalog_name:path}")
async def catalog_metadata(catalog_name: str):
    """
    Return comprehensive catalog metadata similar to TopCat's table info.
    """
    catalogs_dir = Path(CATALOGS_DIRECTORY)  # Updated
    try:
        catalog_table = get_astropy_table_from_catalog(catalog_name, catalogs_dir)
        if catalog_table is None:
            raise HTTPException(status_code=404, detail=f"Could not load catalog '{catalog_name}'.")

        # Extract detailed column information
        columns_info = []
        for col_name in catalog_table.colnames:
            col = catalog_table[col_name]
            col_info = {
                "name": col_name,
                "dtype": str(col.dtype),
                "kind": col.dtype.kind,
                "is_numeric": col.dtype.kind in ('i', 'u', 'f', 'c'),
                "is_boolean": col.dtype.kind == 'b',
                "is_string": col.dtype.kind in ('S', 'U', 'O'),
                "unit": getattr(col, 'unit', None),
                "description": getattr(col, 'description', ''),
                "format": getattr(col, 'format', None)
            }
            
            # Add sample values and basic stats
            if len(catalog_table) > 0:
                try:
                    sample_size = min(10, len(col))
                    sample_values = col[:sample_size]
                    
                    col_info["sample_values"] = [str(v) for v in sample_values]
                    
                    # Basic statistics for numeric columns
                    if col_info["is_numeric"]:
                        try:
                            valid_data = col[~np.isnan(col.astype(float))]
                            if len(valid_data) > 0:
                                col_info["stats"] = {
                                    "min": float(np.min(valid_data)),
                                    "max": float(np.max(valid_data)),
                                    "mean": float(np.mean(valid_data)),
                                    "std": float(np.std(valid_data)),
                                    "null_count": len(col) - len(valid_data)
                                }
                        except:
                            pass
                    
                    # Unique value info for categorical columns
                    elif col_info["is_string"] or col_info["is_boolean"]:
                        try:
                            unique_vals = np.unique(col[:100])  # Sample for performance
                            col_info["unique_info"] = {
                                "unique_count": len(unique_vals),
                                "unique_sample": [str(v) for v in unique_vals[:5]]
                            }
                        except:
                            pass
                            
                except Exception as e:
                    logger.warning(f"Error processing column {col_name}: {e}")
                    col_info["sample_values"] = []
            
            columns_info.append(col_info)

        # Table-level metadata
        table_info = {
            "catalog_name": catalog_name,
            "total_rows": len(catalog_table),
            "total_columns": len(catalog_table.colnames),
            "columns": columns_info,
            "column_names": catalog_table.colnames,
            "memory_usage_mb": catalog_table.nbytes / (1024 * 1024) if hasattr(catalog_table, 'nbytes') else None,
            "table_meta": dict(catalog_table.meta) if hasattr(catalog_table, 'meta') else {}
        }

        return JSONResponse(content=table_info)

    except Exception as e:
        logger.error(f"Error getting catalog metadata: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error getting catalog metadata: {str(e)}")


@app.get("/catalog-metadata/")
async def catalog_metadata_query(catalog_name: str = Query(..., description="Catalog path or name (supports files/uploads)") ):
    return await catalog_metadata(catalog_name)



@app.get("/catalog-column-analysis/{catalog_name:path}/{column_name}")
async def catalog_column_analysis(catalog_name: str, column_name: str, sample_size: int = Query(CATALOG_COLUMN_ANALYSIS_SAMPLE_SIZE)):  # Updated
    """
    Provide detailed analysis of a specific column, similar to TopCat's column info.
    """
    catalogs_dir = Path(CATALOGS_DIRECTORY)  # Updated
    try:
        catalog_table = get_astropy_table_from_catalog(catalog_name, catalogs_dir)
        if catalog_table is None:
            raise HTTPException(status_code=404, detail=f"Could not load catalog '{catalog_name}'.")

        if column_name not in catalog_table.colnames:
            raise HTTPException(status_code=400, detail=f"Column '{column_name}' not found in catalog.")

        col_data = catalog_table[column_name]
        
        # Sample data for analysis
        data_size = len(col_data)
        if data_size > sample_size:
            # Random sampling for better representation
            indices = np.random.choice(data_size, sample_size, replace=False)
            sample_data = col_data[indices]
        else:
            sample_data = col_data
        
        analysis = {
            "column_name": column_name,
            "total_rows": data_size,
            "sample_size": len(sample_data),
            "dtype": str(col_data.dtype),
            "unit": str(getattr(col_data, 'unit', '')),
            "description": str(getattr(col_data, 'description', ''))
        }

        # Numeric analysis
        if col_data.dtype.kind in ('i', 'u', 'f'):
            try:
                valid_data = sample_data[~np.isnan(sample_data.astype(float))]
                if len(valid_data) > 0:
                    analysis["numeric_stats"] = {
                        "count": len(valid_data),
                        "null_count": len(sample_data) - len(valid_data),
                        "min": float(np.min(valid_data)),
                        "max": float(np.max(valid_data)),
                        "mean": float(np.mean(valid_data)),
                        "median": float(np.median(valid_data)),
                        "std": float(np.std(valid_data)),
                        "q25": float(np.percentile(valid_data, 25)),
                        "q75": float(np.percentile(valid_data, 75)),
                        "histogram": calculate_histogram(valid_data)
                    }
            except Exception as e:
                analysis["error"] = f"Error calculating numeric stats: {str(e)}"
        
        # Categorical analysis
        else:
            try:
                str_data = [str(x) for x in sample_data]
                unique_values, counts = np.unique(str_data, return_counts=True)
                
                # Sort by frequency
                sorted_indices = np.argsort(counts)[::-1]
                unique_values = unique_values[sorted_indices]
                counts = counts[sorted_indices]
                
                analysis["categorical_stats"] = {
                    "unique_count": len(unique_values),
                    "most_common": [
                        {"value": str(val), "count": int(count)} 
                        for val, count in zip(unique_values[:20], counts[:20])
                    ],
                    "diversity_index": len(unique_values) / len(sample_data) if len(sample_data) > 0 else 0
                }
            except Exception as e:
                analysis["error"] = f"Error calculating categorical stats: {str(e)}"

        return JSONResponse(content=analysis)

    except Exception as e:
        logger.error(f"Error analyzing column: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error analyzing column: {str(e)}")

def calculate_histogram(data, bins=CATALOG_ANALYSIS_HISTOGRAM_BINS):  # Updated
    """Calculate histogram data for numeric columns."""
    try:
        counts, bin_edges = np.histogram(data, bins=bins)
        return {
            "bins": [float(x) for x in bin_edges],
            "counts": [int(x) for x in counts]
        }
    except:
        return None
# Endpoint for exporting filtered data
@app.get("/catalog-export/{catalog_name}")
async def export_catalog_data(
    catalog_name: str,
    format: str = Query(DEFAULT_EXPORT_FORMAT, regex="^(csv|json|fits)$"),
    search: Optional[str] = Query(None),
    filters: Optional[str] = Query(None),
    columns: Optional[str] = Query(None),
    max_rows: int = Query(MAX_EXPORT_ROWS, le=50000)
):
    """
    Export catalog data in various formats with applied filters.
    """
    # This would implement export functionality
    # For now, return a placeholder
    return JSONResponse(content={
        "message": f"Export functionality for {format} format",
        "catalog_name": catalog_name,
        "applied_filters": {"search": search, "filters": filters, "columns": columns},
        "max_rows": max_rows
    })

@app.get("/file-size/{filepath:path}")
async def get_file_size(filepath: str):
    """Get the size of a file in the files directory."""
    try:
        # Base directory is "files"
        base_dir = Path(FILES_DIRECTORY)  # Updated
        
        # Construct the full path
        file_path = base_dir / filepath
        
        # Ensure the file exists
        if not file_path.exists():
            return JSONResponse(
                status_code=404,
                content={"error": f"File not found: {filepath}"}
            )
        
        # Ensure the file is within the files directory (security check)
        if ".." in Path(filepath).parts:
            return JSONResponse(
                status_code=403,
                content={"error": "Access denied: file is outside the files directory"}
            )
        
        # Get file size
        file_size = file_path.stat().st_size
        
        return JSONResponse(content={
            "path": filepath,
            "size": file_size,
            "formatted_size": format_file_size(file_size)
        })
    except Exception as e:
        print(f"Error getting file size: {str(e)}")
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to get file size: {str(e)}"}
        )

# Helper function to format file size
def format_file_size(bytes):
    """Format file size in human-readable format."""
    if bytes < 1024:
        return f"{bytes} B"
    elif bytes < 1024 * 1024:
        return f"{bytes / 1024:.1f} KB"
    elif bytes < 1024 * 1024 * 1024:
        return f"{bytes / (1024 * 1024):.1f} MB"
    else:
        return f"{bytes / (1024 * 1024 * 1024):.1f} GB"

# Add this to the bottom of your main.py file to properly initialize the tile generators
# from the FITS data loaded by the client

# Function to register new FITS data for tiling

# Add this to your existing main.py file

# Import the necessary modules at the top of the file
import subprocess
import sys
import os
import json
import traceback
from fastapi import Form
from fastapi.responses import JSONResponse

# Helper function to load catalog as Astropy Table
from astropy.table import Table # Ensure Table is imported


from typing import Union, Optional
from urllib.parse import unquote
from pathlib import Path
from astropy.table import Table
from astropy.io import fits


def _catalog_column_units_map(table) -> dict:
    """Map column name -> unit string from an Astropy Table (for overlay value suffixes)."""
    out = {}
    if table is None:
        return out
    try:
        for cn in table.colnames:
            col = table[cn]
            u = getattr(col, "unit", None)
            if u is None:
                continue
            s = str(u).strip()
            if not s:
                continue
            sl = s.lower()
            if sl in ("none", "---", "dimensionless", "unitless"):
                continue
            out[str(cn)] = s
    except Exception:
        pass
    return out


def resolve_catalog_file_path(catalog_name: str) -> Optional[Path]:
    """Resolve a catalog reference to an on-disk FITS path (catalogs/, files/uploads/, files/)."""
    base_dir = Path(".").resolve()
    norm_name = unquote(str(catalog_name)).replace("\\", "/").strip()
    if not norm_name:
        return None

    basename = Path(norm_name).name
    candidates: list[Path] = []

    if norm_name.startswith(f"{FILES_DIRECTORY}/"):
        candidates.append(base_dir / norm_name)
    if norm_name.startswith(f"{CATALOGS_DIRECTORY}/"):
        candidates.append(base_dir / norm_name)
    if norm_name.startswith(f"{UPLOADS_DIRECTORY}/"):
        candidates.append(base_dir / norm_name)
    try:
        if Path(norm_name).is_absolute():
            candidates.append(Path(norm_name))
    except Exception:
        pass

    for name_variant in (norm_name, norm_name.replace(" ", "+"), basename, basename.replace(" ", "+")):
        candidates.extend([
            base_dir / name_variant,
            base_dir / CATALOGS_DIRECTORY / name_variant,
            base_dir / UPLOADS_DIRECTORY / name_variant,
            base_dir / FILES_DIRECTORY / name_variant,
        ])

    seen: set[str] = set()
    for cand in candidates:
        try:
            key = str(cand.resolve()).lower()
        except Exception:
            key = str(cand).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            if cand.is_file():
                return cand
        except Exception:
            continue
    return None


def get_astropy_table_from_catalog(catalog_name: str, catalogs_dir_path: Path) -> Optional[Table]:
   catalog_file_path = resolve_catalog_file_path(catalog_name)
   if catalog_file_path is None:
       # Legacy fallback: name relative to catalogs_dir_path only
       base_dir = Path(".").resolve()
       norm_name = unquote(str(catalog_name)).replace('\\', '/').strip()
       if norm_name.startswith(f"{FILES_DIRECTORY}/"):
           catalog_file_path_as_is = base_dir / norm_name
       elif Path(catalog_name).is_absolute():
           catalog_file_path_as_is = Path(catalog_name)
       else:
           catalog_file_path_as_is = catalogs_dir_path / catalog_name
       if catalog_file_path_as_is.exists():
           catalog_file_path = catalog_file_path_as_is
           print(f"[get_astropy_table_from_catalog] Found catalog file directly: {catalog_file_path}")
       else:
           catalog_name_with_plus = catalog_name.replace(' ', '+')
           if norm_name.startswith(f"{FILES_DIRECTORY}/"):
               catalog_file_path_with_plus = base_dir / catalog_name_with_plus
           elif Path(catalog_name_with_plus).is_absolute():
               catalog_file_path_with_plus = Path(catalog_name_with_plus)
           else:
               catalog_file_path_with_plus = catalogs_dir_path / catalog_name_with_plus
           if catalog_file_path_with_plus.exists():
               catalog_file_path = catalog_file_path_with_plus
               print(f"[get_astropy_table_from_catalog] Found catalog file by replacing spaces with '+': {catalog_file_path}")
           else:
               print(f"[get_astropy_table_from_catalog] Catalog file {catalog_file_path_as_is} (and with '+' replacements) does not exist.")
               return None
   else:
       print(f"[get_astropy_table_from_catalog] Resolved catalog file: {catalog_file_path}")

   try:
       with fits.open(catalog_file_path) as hdul:
           table_hdu_index = -1
           # Prefer BinTableHDU, search all HDUs
           for i, hdu_item in enumerate(hdul):
               if isinstance(hdu_item, fits.BinTableHDU):
                   table_hdu_index = i
                   print(f"[get_astropy_table_from_catalog] Found BinTableHDU for '{catalog_name}' at index {i}.")
                   break
           
           if table_hdu_index == -1: # Fallback if no BinTableHDU
               if len(hdul) > 1 and isinstance(hdul[1], (fits.TableHDU, fits.BinTableHDU)): # Common for catalogs to be in HDU 1
                   table_hdu_index = 1
                   print(f"[get_astropy_table_from_catalog] No BinTableHDU found, using HDU 1 for '{catalog_name}'.")
               elif isinstance(hdul[0], (fits.TableHDU, fits.BinTableHDU)): # If primary HDU is a table
                   table_hdu_index = 0
                   print(f"[get_astropy_table_from_catalog] No BinTableHDU found, using Primary HDU 0 for '{catalog_name}'.")
               else: # Search all HDUs for any TableHDU as a last resort
                   for i, hdu_item in enumerate(hdul):
                       if isinstance(hdu_item, fits.TableHDU):
                           table_hdu_index = i
                           print(f"[get_astropy_table_from_catalog] Found TableHDU for '{catalog_name}' at index {i} (fallback).")
                           break
                   if table_hdu_index == -1:
                       print(f"[get_astropy_table_from_catalog] No suitable TableHDU or BinTableHDU found in '{catalog_name}'.")
                       return None
           print(f"[get_astropy_table_from_catalog] Loading Astropy Table from '{catalog_name}', HDU index {table_hdu_index}")
           table = Table(hdul[table_hdu_index].data)
           return table
   except Exception as e:
       print(f"[get_astropy_table_from_catalog] Error loading catalog '{catalog_name}' as Astropy Table: {e}")
       import traceback
       traceback.print_exc()
       return None
# Helper function similar to parse_jwst_wcs from peak_finder.py
def _prepare_jwst_header_for_wcs(header):
    """
    Prepares a FITS header for WCS processing, especially for JWST files.
    - Handles potential conflicts between PC and CD matrix keywords.
    - If CD matrix is present, it's preferred and PC keywords are removed.
    - If only PC matrix is present, ensures off-diagonal terms are set (defaulting to 0).
    """
    new_header = header.copy()
    
    return new_header
def analyze_wcs_orientation(header, data=None):
    """
    Analyze WCS header to determine coordinate system orientation and optionally flip data
    
    Parameters:
    -----------
    header : astropy.io.fits.Header
        FITS header containing WCS information
    data : numpy.ndarray, optional
        Image data array to flip if Y-axis is inverted
        
    Returns:
    --------
    flip_y : bool
        True if Y-axis is flipped (dy should be multiplied by -1)
    determinant : float
        Determinant of the transformation matrix
    flipped_data : numpy.ndarray or None
        Flipped data array if data was provided and flip was needed, otherwise None
    """
    
    try:
        # Get coordinate system types for reference
        ctype1 = header.get('CTYPE1', '').strip()
        ctype2 = header.get('CTYPE2', '').strip()
        
        print(f"Coordinate types: CTYPE1={ctype1}, CTYPE2={ctype2}")
        
        # Get transformation matrix elements
        # Check for both CD matrix and PC matrix formats
        if 'CD1_1' in header:
            # CD matrix format
            cd11 = header.get('CD1_1', 0)
            cd12 = header.get('CD1_2', 0)
            cd21 = header.get('CD2_1', 0)
            cd22 = header.get('CD2_2', 0)
            print(f"Using CD matrix: CD11={cd11}, CD12={cd12}, CD21={cd21}, CD22={cd22}")
        elif 'PC1_1' in header:
            # PC matrix format with CDELT
            pc11 = header.get('PC1_1', 1)
            pc12 = header.get('PC1_2', 0)
            pc21 = header.get('PC2_1', 0)
            pc22 = header.get('PC2_2', 1)
            cdelt1 = header.get('CDELT1', 1)
            cdelt2 = header.get('CDELT2', 1)
            
            # Convert PC matrix to CD matrix
            cd11 = pc11 * cdelt1
            cd12 = pc12 * cdelt1
            cd21 = pc21 * cdelt2
            cd22 = pc22 * cdelt2
            print(f"Using PC matrix: PC11={pc11}, PC12={pc12}, PC21={pc21}, PC22={pc22}")
            print(f"CDELT1={cdelt1}, CDELT2={cdelt2}")
            print(f"Equivalent CD matrix: CD11={cd11}, CD12={cd12}, CD21={cd21}, CD22={cd22}")
        else:
            # Simple CDELT format (like ALMA)
            cdelt1 = header.get('CDELT1', 1)
            cdelt2 = header.get('CDELT2', 1)
            cd11 = cdelt1
            cd12 = 0
            cd21 = 0
            cd22 = cdelt2
            print(f"Using simple CDELT format: CDELT1={cdelt1}, CDELT2={cdelt2}")
            print(f"Equivalent CD matrix: CD11={cd11}, CD12={cd12}, CD21={cd21}, CD22={cd22}")
        
        # Calculate determinant
        determinant = cd11 * cd22 - cd12 * cd21
        print(f"Transformation matrix determinant: {determinant}")
        
        # Initialize flip decision based on WCS properties
        flip_y = False
        
        # Primary logic: check determinant for coordinate system handedness
        if determinant < 0:
            print("Negative determinant detected: coordinate system is flipped")
            flip_y = True
        else:
            print("Positive determinant: standard coordinate system orientation")
            flip_y = False
        
        # Secondary check: CD22 sign (Y-axis direction)
        if cd22 < 0:
            print("CD22 is negative: Y-axis is inverted")
            # If determinant was positive but CD22 is negative, we might need to flip
            if determinant > 0:
                flip_y = True
        
        # Additional check for very small determinants (near rotation singularities)
        if abs(determinant) < 1e-15:
            print("Warning: Very small determinant, coordinate system may be near singular")
            # Fall back to CD22 sign in this case
            flip_y = cd22 < 0
        
        # Additional diagnostic information
        print(f"CD22 (Y-axis scale): {cd22}")
        if cd22 < 0:
            print("CD22 is negative: Y-axis is inverted in WCS")
        else:
            print("CD22 is positive: Y-axis is normal in WCS")
        
        print(f"Final decision: flip_y = {flip_y}")
        
        # Handle data flipping if data is provided
        flipped_data = None
        if data is not None:
            if flip_y:
                flipped_data = np.flipud(data)  # Flip data upside down
                print("Applied Y-flip to image data (flipped upside down)")
            else:
                flipped_data = data.copy()  # Return copy of original data
                print("No Y-flip applied to image data")
        
        return flip_y, determinant, flipped_data
        
    except Exception as e:
        print(f"Error in analyze_wcs_orientation: {e}")
        import traceback
        print(traceback.format_exc())
        # Return standard orientation with original or copied data
        flipped_data = data.copy() if data is not None else None
        return False, 1.0, flipped_data
def load_catalog_data(catalog_path_str, request: Request = None):
    """
    Load catalog (FITS table or ASCII/CSV/TSV) and compute pixel x/y that match
    the displayed image.

    - Uses the viewer WCS if available (app.state.current_wcs_object)
    - Computes array-space pixels with origin=0
    - Applies ONLY a post-conversion vertical flip using IMAGE HEIGHT when
      analyze_wcs_orientation(...) indicates a vertical flip
    - Returns both:
        x,y                → top-left image pixels (use for drawing/OSD)
        x_bottom_left,y_bottom_left → FITS-like bottom-left pixels (use for readout)
    """
    catalog_path = Path(catalog_path_str)
    catalog_name = catalog_path.name
    print(f"load_catalog_data called for: {catalog_name}")

    try:
        catalog_data = []
        reserved_obj_keys = {
            'ra',
            'dec',
            'x',
            'y',
            'x_bottom_left',
            'y_bottom_left',
            'radius_pixels',
            'passesfilter',
            'index',
            '__catalog_columns'
        }

        def _attach_row_columns(obj: dict, row, column_names) -> None:
            if not column_names:
                return
            col_map = obj.get('__catalog_columns')
            if col_map is None:
                col_map = {}
                obj['__catalog_columns'] = col_map
            for col_name in column_names:
                key_str = str(col_name)
                try:
                    value = _to_py(row[col_name])
                except Exception:
                    continue
                col_map[key_str] = value
                normalized = key_str.strip().lower()
                if normalized and normalized not in reserved_obj_keys and key_str not in obj:
                    obj[key_str] = value

        # Prefer session-scoped viewer state when available
        session_data = None
        if request is not None:
            sess = getattr(request.state, "session", None)
            if sess is not None:
                session_data = sess.data

        fits_file = (session_data.get("current_fits_file") if session_data else getattr(app.state, "current_fits_file", None))
        hdu_index = int(session_data.get("current_hdu_index", 0) if session_data else getattr(app.state, "current_hdu_index", 0))
        rgb_generator = _get_rgb_generator(session_data, create=False) if session_data is not None else None
        rgb_frame = None
        if rgb_generator is not None:
            try:
                rgb_frame = rgb_generator._rgb_frame()
            except Exception:
                rgb_frame = None

        if rgb_frame is not None and rgb_frame.get("base") is not None:
            base = rgb_frame["base"]
            image_wcs = getattr(base, "wcs", None)
            image_height = int(rgb_frame.get("height") or base.height)
            image_width = int(rgb_frame.get("width") or base.width)
            flip_y = False
            try:
                base_meta = rgb_generator.channel_meta.get(rgb_frame.get("base_channel")) or {}
                if base_meta.get("filepath"):
                    fits_file = str(_resolve_browser_fits_path(base_meta.get("filepath")))
                    hdu_index = int(base_meta.get("hdu", getattr(base, "hdu_index", 0)))
            except Exception:
                pass
        elif not fits_file:
            print("No FITS file currently selected")
            return []
        else:
            # Prefer exact viewer WCS if present
            image_wcs = (session_data.get("current_wcs_object") if session_data else getattr(app.state, "current_wcs_object", None))
            image_height: int | None = None
            image_width: int | None = None
            flip_y = False

            # Determine flip_y and image_height from the displayed image
            try:
                with fits.open(fits_file) as hdul:
                    if not (0 <= hdu_index < len(hdul)):
                        hdu_index = 0

                    # IMPORTANT PERFORMANCE NOTE:
                    # Avoid touching `hdu.data` here — for large FITS images it forces reading the full array
                    # from disk/network, which can take minutes. We only need header + NAXIS sizing.
                    def _is_image_hdu(h) -> bool:
                        try:
                            hdr = getattr(h, 'header', None)
                            if hdr is None:
                                return False
                            naxis = int(hdr.get('NAXIS', 0) or 0)
                            if naxis < 2:
                                return False
                            n1 = hdr.get('NAXIS1', None)
                            n2 = hdr.get('NAXIS2', None)
                            return (n1 is not None and n2 is not None and int(n1) > 0 and int(n2) > 0)
                        except Exception:
                            return False

                    image_hdu = hdul[hdu_index]
                    if not _is_image_hdu(image_hdu):
                        image_hdu = next((h for h in hdul if _is_image_hdu(h)), None)
                    if image_hdu is None:
                        print("No image HDU found in FITS file")
                        return []

                    fy, _, _ = analyze_wcs_orientation(image_hdu.header, None)
                    flip_y = bool(fy)
                    # IMPORTANT: vertical flip uses the number of rows (height)
                    image_height = int(image_hdu.header.get('NAXIS2', 0))
                    image_width = int(image_hdu.header.get('NAXIS1', 0))

                    if image_wcs is None:
                        try:
                            wcs_header = _prepare_jwst_header_for_wcs(image_hdu.header)
                        except Exception:
                            wcs_header = image_hdu.header
                        image_wcs = WCS(wcs_header)
                # Reduce to celestial (2D) WCS if header contains extra axes (e.g., spectral, Stokes)
                try:
                    if image_wcs is not None:
                        if hasattr(image_wcs, 'celestial'):
                            image_wcs = image_wcs.celestial
                        else:
                            # Fallback for older astropy
                            image_wcs = image_wcs.sub(['celestial'])
                except Exception:
                    # If subsetting fails, leave image_wcs as-is; downstream guard handles errors
                    pass
            except Exception:
                print(f"WCS/init error: {e}")
                image_wcs = None

        # Pixel scale for converting angular radii -> pixels (if needed)
        arcsec_per_pixel = None
        try:
            if image_wcs is not None and getattr(image_wcs, "has_celestial", False):
                arcsec_per_pixel = float(_compute_arcsec_per_pixel(image_wcs))
                if not np.isfinite(arcsec_per_pixel) or arcsec_per_pixel <= 0:
                    arcsec_per_pixel = None
        except Exception:
            arcsec_per_pixel = None

        # Column mapping must come from explicit overrides only
        ra_col = dec_col = resolution_col = color_col = None
        size_unit = None
        constant_radius_pixels: float | None = None

        # Allow one-shot override via query params or headers (highest precedence)
        try:
            if request is not None and hasattr(request, 'query_params'):
                qp = request.query_params
                ra_override = qp.get('ra_col')
                dec_override = qp.get('dec_col')
                res_override = qp.get('size_col') or qp.get('resolution_col')
                unit_override = qp.get('size_unit')
                color_override = qp.get('color_col')
                if ra_override:
                    ra_col = ra_override
                if dec_override:
                    dec_col = dec_override
                if res_override:
                    # Support constant radii passed as size_col=10 (instead of a column name)
                    try:
                        const_r = float(str(res_override).strip())
                        if np.isfinite(const_r) and const_r > 0:
                            # Interpret constant using size_unit if provided
                            unit_txt = (unit_override or "").strip().lower()
                            if unit_txt in ("arcsec", "arcsecs", "arcsecond", "arcseconds", "asec", "\""):
                                if arcsec_per_pixel is not None:
                                    const_r = float(const_r) / max(float(arcsec_per_pixel), 1e-12)
                            elif unit_txt in ("deg", "degree", "degrees"):
                                if arcsec_per_pixel is not None:
                                    const_r = (float(const_r) * 3600.0) / max(float(arcsec_per_pixel), 1e-12)
                            elif unit_txt in ("rad", "radian", "radians"):
                                if arcsec_per_pixel is not None:
                                    const_r = (float(const_r) * (180.0 / np.pi) * 3600.0) / max(float(arcsec_per_pixel), 1e-12)
                            # else: treat as pixels by default
                            constant_radius_pixels = float(const_r)
                            resolution_col = None
                        else:
                            resolution_col = res_override
                    except Exception:
                        resolution_col = res_override
                if unit_override:
                    size_unit = unit_override
                if color_override:
                    color_col = color_override
            # Header-based fallback (in case query params were stripped by caller)
            if request is not None and hasattr(request, 'headers'):
                hdr = request.headers
                ra_hdr = hdr.get('x-ra-col')
                dec_hdr = hdr.get('x-dec-col')
                res_hdr = hdr.get('x-size-col') or hdr.get('x-resolution-col')
                unit_hdr = hdr.get('x-size-unit')
                color_hdr = hdr.get('x-color-col')
                if ra_hdr and not ra_col:
                    ra_col = ra_hdr
                if dec_hdr and not dec_col:
                    dec_col = dec_hdr
                if res_hdr and not resolution_col and constant_radius_pixels is None:
                    try:
                        const_r = float(str(res_hdr).strip())
                        if np.isfinite(const_r) and const_r > 0:
                            # Interpret constant using header-provided size unit if present
                            unit_txt = (unit_hdr or "").strip().lower()
                            if unit_txt in ("arcsec", "arcsecs", "arcsecond", "arcseconds", "asec", "\""):
                                if arcsec_per_pixel is not None:
                                    const_r = float(const_r) / max(float(arcsec_per_pixel), 1e-12)
                            elif unit_txt in ("deg", "degree", "degrees"):
                                if arcsec_per_pixel is not None:
                                    const_r = (float(const_r) * 3600.0) / max(float(arcsec_per_pixel), 1e-12)
                            elif unit_txt in ("rad", "radian", "radians"):
                                if arcsec_per_pixel is not None:
                                    const_r = (float(const_r) * (180.0 / np.pi) * 3600.0) / max(float(arcsec_per_pixel), 1e-12)
                            constant_radius_pixels = float(const_r)
                            resolution_col = None
                        else:
                            resolution_col = res_hdr
                    except Exception:
                        resolution_col = res_hdr
                if unit_hdr and not size_unit:
                    size_unit = unit_hdr
                if color_hdr and not color_col:
                    color_col = color_hdr
            # Ultimate fallback: inspect ASGI raw headers (bytes)
            if request is not None and hasattr(request, 'scope') and isinstance(request.scope, dict):
                try:
                    raw_headers = request.scope.get('headers') or []
                    # headers are list of (key: bytes, value: bytes)
                    for k_b, v_b in raw_headers:
                        try:
                            k = k_b.decode('latin1').lower()
                            v = v_b.decode('latin1')
                        except Exception:
                            continue
                        if not ra_col and k == 'x-ra-col' and v:
                            ra_col = v
                        elif not dec_col and k == 'x-dec-col' and v:
                            dec_col = v
                        elif not resolution_col and constant_radius_pixels is None and (k == 'x-size-col' or k == 'x-resolution-col') and v:
                            try:
                                const_r = float(str(v).strip())
                                if np.isfinite(const_r) and const_r > 0:
                                    # Interpret constant using any discovered x-size-unit
                                    unit_txt = (size_unit or "").strip().lower()
                                    if unit_txt in ("arcsec", "arcsecs", "arcsecond", "arcseconds", "asec", "\""):
                                        if arcsec_per_pixel is not None:
                                            const_r = float(const_r) / max(float(arcsec_per_pixel), 1e-12)
                                    elif unit_txt in ("deg", "degree", "degrees"):
                                        if arcsec_per_pixel is not None:
                                            const_r = (float(const_r) * 3600.0) / max(float(arcsec_per_pixel), 1e-12)
                                    elif unit_txt in ("rad", "radian", "radians"):
                                        if arcsec_per_pixel is not None:
                                            const_r = (float(const_r) * (180.0 / np.pi) * 3600.0) / max(float(arcsec_per_pixel), 1e-12)
                                    constant_radius_pixels = float(const_r)
                                    resolution_col = None
                                else:
                                    resolution_col = v
                            except Exception:
                                resolution_col = v
                        elif not size_unit and k == 'x-size-unit' and v:
                            size_unit = v
                        elif not color_col and k == 'x-color-col' and v:
                            color_col = v
                except Exception:
                    pass
        except Exception:
            pass

        # Require explicit RA/Dec via overrides
        if not ra_col or not dec_col:
            print("[load_catalog_data] Missing required RA/Dec overrides (ra_col/dec_col).")
            return []

        rows = None
        rows_column_names = []
        full_rows_data = None
        full_column_names = []
        lower_cols = []
        galaxy_col_name = None

        if catalog_path.suffix.lower() in ('.fits', '.fit'):
            with fits.open(catalog_path) as hdul:
                table_hdus = [h for h in hdul if isinstance(h, fits.BinTableHDU) or isinstance(h, fits.TableHDU)]
                if not table_hdus:
                    print("No table found in FITS catalog")
                    return []

                def _normalize_colname(name):
                    try:
                        if isinstance(name, (bytes, bytearray)):
                            return name.decode('utf-8', errors='ignore')
                        return str(name)
                    except Exception:
                        return str(name)

                selected_hdu = None
                selected_ra = ra_col
                selected_dec = dec_col
                selected_res = resolution_col

                # 1) If overrides provided, pick an HDU that contains them
                try:
                    print(f"[load_catalog_data] Overrides -> ra_col={ra_col} dec_col={dec_col} size_col={resolution_col}")
                except Exception:
                    pass
                if ra_col or dec_col or resolution_col:
                    for h in table_hdus:
                        try:
                            column_names = getattr(getattr(h, 'columns', None), 'names', None) or []
                            normalized = [_normalize_colname(c).strip() for c in column_names]
                            lm = {name.lower(): name for name in normalized}
                            try:
                                print(f"[load_catalog_data] HDU cols: {normalized[:10]} ... total={len(normalized)}")
                            except Exception:
                                pass
                            ok = True
                            if ra_col and ra_col.lower() not in lm:
                                ok = False
                            if dec_col and dec_col.lower() not in lm:
                                ok = False
                            if resolution_col and resolution_col.lower() not in lm:
                                ok = False
                            if ok:
                                selected_hdu = h
                                selected_ra = lm.get(ra_col.lower()) if ra_col else None
                                selected_dec = lm.get(dec_col.lower()) if dec_col else None
                                selected_res = lm.get(resolution_col.lower()) if resolution_col else None
                                break
                        except Exception:
                            continue

                if selected_hdu is None:
                    print("[load_catalog_data] Specified RA/Dec columns not found in any FITS table HDU.")
                    return []

                all_column_names = [
                    _normalize_colname(c).strip()
                    for c in getattr(selected_hdu.columns, 'names', []) or []
                ]
                lower_cols = [c.lower() for c in all_column_names]
                ra_col = selected_ra
                dec_col = selected_dec
                resolution_col = selected_res

                needed_columns = []

                def _append_needed(name: str | None):
                    if name and name not in needed_columns:
                        needed_columns.append(name)

                _append_needed(selected_ra)
                _append_needed(selected_dec)
                _append_needed(selected_res)
                _append_needed(color_col)

                for cand in all_column_names:
                    if cand.strip().lower() in [n.lower() for n in RGB_GALAXY_COLUMN_NAMES]:
                        galaxy_col_name = cand
                        _append_needed(cand)
                        break

                if not needed_columns:
                    needed_columns = all_column_names[:]

                from astropy.table import Table  # local import to ensure symbol defined
                col_data = {}
                for name in needed_columns:
                    try:
                        col_data[name] = selected_hdu.data.field(name)
                    except Exception:
                        continue
                rows = Table(col_data)
                rows_column_names = list(rows.colnames)
                full_rows_data = selected_hdu.data
                full_column_names = list(all_column_names)
        else:
            from astropy.table import Table
            try:
                table = Table.read(catalog_path, format='ascii')
            except Exception:
                try:
                    table = Table.read(catalog_path, format='csv')
                except Exception:
                    table = Table.read(catalog_path, format='tab')

            rows = table
            lower_cols = [str(c).strip().lower() for c in table.colnames]
            rows_column_names = list(table.colnames)
            full_rows_data = rows
            full_column_names = list(rows_column_names)

            # Validate required columns exist using overrides only
            if ra_col.lower() not in lower_cols or dec_col.lower() not in lower_cols:
                print("[load_catalog_data] Specified RA/Dec columns not found in ASCII/CSV catalog.")
                return []
            # Map to actual column names with original case
            ra_col = table.colnames[lower_cols.index(ra_col.lower())]
            dec_col = table.colnames[lower_cols.index(dec_col.lower())]
            if resolution_col and resolution_col.lower() in lower_cols:
                resolution_col = table.colnames[lower_cols.index(resolution_col.lower())]
            else:
                resolution_col = None
            if color_col and color_col.lower() in lower_cols:
                color_col = table.colnames[lower_cols.index(color_col.lower())]
                if color_col not in rows_column_names:
                    rows = rows[[*rows_column_names, color_col]]
                    rows_column_names = list(rows.colnames)
            for name in table.colnames:
                if str(name).strip().lower() in [n.lower() for n in RGB_GALAXY_COLUMN_NAMES]:
                    galaxy_col_name = str(name)
                    break

        if rows is None:
            print(f"[load_catalog_data] Failed to load rows for '{catalog_name}'.")
            return []
        if not rows_column_names:
            rows_column_names = [ra_col, dec_col] if ra_col and dec_col else []
        if galaxy_col_name is None:
            search_columns = list(rows_column_names) if rows_column_names else full_column_names
            for name in search_columns:
                if str(name).strip().lower() in [n.lower() for n in RGB_GALAXY_COLUMN_NAMES]:
                    galaxy_col_name = str(name)
                    break
        if full_rows_data is None:
            full_rows_data = rows
        if not full_column_names:
            full_column_names = list(rows_column_names)

        # Build objects
        def _to_py(v):
            try:
                if hasattr(v, 'item'):
                    return v.item()
                if isinstance(v, (bytes, bytearray)):
                    return v.decode('utf-8', errors='ignore')
                # Handle masked values by treating masked as NaN
                try:
                    import numpy.ma as ma
                    if ma.isMaskedArray(v):
                        return float('nan') if bool(getattr(v, 'mask', False)) else _to_py(v.data)
                except Exception:
                    pass
                return v
            except Exception:
                return None
        def _parse_sexagesimal(s: str, is_ra: bool) -> float:
            try:
                import re
                txt = str(s).strip().lower()
                nums = re.findall(r'[+-]?\d+(?:\.\d+)?', txt)
                if not nums:
                    return float('nan')
                a0 = float(nums[0])
                a1 = float(nums[1]) if len(nums) > 1 else 0.0
                a2 = float(nums[2]) if len(nums) > 2 else 0.0
                sign = -1.0 if a0 < 0 else 1.0
                a0 = abs(a0)
                val = a0 + a1/60.0 + a2/3600.0
                if is_ra:
                    return sign * val * 15.0
                return sign * val
            except Exception:
                return float('nan')

        def _normalize_coord(val, is_ra: bool, col_name: str | None = None) -> float:
            try:
                # Astropy Quantity with units
                try:
                    from astropy import units as u  # local import to avoid top-level dependency issues
                    if hasattr(val, 'unit') and getattr(val, 'unit') is not None:
                        q = val
                        # Convert any angle unit (including hourangle, rad) to degrees
                        try:
                            deg_val = q.to(u.deg)
                            return float(deg_val.value)
                        except Exception:
                            # If direct to deg fails, try hourangle -> deg explicitly
                            try:
                                deg_val = (q.to(u.hourangle)).to(u.deg)
                                return float(deg_val.value)
                            except Exception:
                                pass
                except Exception:
                    pass

                # string sexagesimal or general string
                if isinstance(val, str):
                    out = _parse_sexagesimal(val, is_ra)
                    if np.isfinite(out):
                        return out
                    # try numeric string
                    val = float(val)
                # numpy scalars
                if hasattr(val, 'item'):
                    val = val.item()
                if isinstance(val, (int, float, np.number)):
                    v = float(val)
                    if not np.isfinite(v):
                        return float('nan')
                    # radians
                    if abs(v) <= (2*np.pi + 1e-6):
                        return v * (180.0/np.pi)
                    # hours for RA
                    if is_ra:
                        name = (col_name or '').lower()
                        if ('hms' in name) or ('hour' in name):
                            return v * 15.0
                    return v
            except Exception:
                return float('nan')
            return float('nan')
        row_indices = []
        for idx in range(len(rows)):
            try:
                r = rows[idx]
                full_row = full_rows_data[idx] if full_rows_data is not None else r
                ra_source = r if ra_col in rows_column_names else full_row
                dec_source = r if dec_col in rows_column_names else full_row
                ra_raw = _to_py(ra_source[ra_col])
                dec_raw = _to_py(dec_source[dec_col])
                ra = _normalize_coord(ra_raw, True, ra_col)
                dec = _normalize_coord(dec_raw, False, dec_col)
                if not (np.isfinite(ra) and np.isfinite(dec)):
                    continue
                obj = {'ra': ra, 'dec': dec, 'x': 0.0, 'y': 0.0, 'radius_pixels': 5.0}
                if constant_radius_pixels is not None:
                    try:
                        if np.isfinite(constant_radius_pixels) and float(constant_radius_pixels) > 0:
                            obj['radius_pixels'] = float(constant_radius_pixels)
                    except Exception:
                        pass
                if galaxy_col_name:
                    try:
                        galaxy_source = r if galaxy_col_name in rows_column_names else full_row
                        gval = _to_py(galaxy_source[galaxy_col_name])
                        if gval is not None and str(gval).strip() != "":
                            obj['galaxy_name'] = str(gval).strip()
                            obj[str(galaxy_col_name)] = str(gval).strip()
                    except Exception:
                        pass
                if resolution_col:
                    try:
                        res_source = r if resolution_col in rows_column_names else full_row
                        rv = float(_to_py(res_source[resolution_col]))
                        if np.isfinite(rv) and rv > 0:
                            # Support angular radius columns (e.g., bmaj in arcsec) by converting using image WCS scale
                            unit_txt = (size_unit or "").strip().lower()
                            treat_as_angular = False
                            if unit_txt in ("arcsec", "arcsecs", "arcsecond", "arcseconds", "asec", "\"", "deg", "degree", "degrees", "rad", "radian", "radians"):
                                treat_as_angular = True
                            elif unit_txt in ("pix", "pixel", "pixels", "px"):
                                treat_as_angular = False
                            else:
                                # Heuristic fallback for missing units
                                if (resolution_col or "").strip().lower() in ("bmaj", "bmin", "fwhm", "major", "minor", "maj", "min"):
                                    treat_as_angular = True

                            if treat_as_angular and arcsec_per_pixel is not None:
                                if unit_txt in ("deg", "degree", "degrees"):
                                    rv_arcsec = rv * 3600.0
                                elif unit_txt in ("rad", "radian", "radians"):
                                    rv_arcsec = rv * (180.0 / np.pi) * 3600.0
                                else:
                                    # default angular unit is arcsec
                                    rv_arcsec = rv
                                obj['radius_pixels'] = float(rv_arcsec) / max(float(arcsec_per_pixel), 1e-12)
                            else:
                                obj['radius_pixels'] = rv
                    except Exception:
                        pass
                catalog_data.append(obj)
                row_indices.append(idx)
            except Exception:
                pass

        # If parsing produced no objects, return early with a clear log
        if not catalog_data:
            print(f"[load_catalog_data] Parsed 0 objects from '{catalog_name}' using RA='{ra_col}' DEC='{dec_col}'.")
            return []

        # RA/Dec → pixels (origin=0), then apply vertical flip using HEIGHT if required
        if image_wcs is not None and image_wcs.has_celestial and catalog_data:
            try:
                ra_arr = np.array([o['ra'] for o in catalog_data])
                dec_arr = np.array([o['dec'] for o in catalog_data])

                chunk_size = max(2000, len(catalog_data) // (os.cpu_count() or 2))
                px = np.empty_like(ra_arr, dtype=float)
                py = np.empty_like(dec_arr, dtype=float)

                def _project_chunk(start, end):
                    sub_px, sub_py = image_wcs.all_world2pix(ra_arr[start:end], dec_arr[start:end], 0)
                    if rgb_frame is not None and rgb_frame.get("base") is not None and rgb_generator is not None:
                        base = rgb_frame["base"]
                        sub_px, sub_py = rgb_generator._wcs_to_display_pixels(base, sub_px, sub_py)
                        sub_px = np.asarray(sub_px, dtype=float) - float(rgb_frame.get("offset_x", 0.0))
                        sub_py = np.asarray(sub_py, dtype=float) - float(rgb_frame.get("offset_y", 0.0))
                    px[start:end] = sub_px
                    py[start:end] = sub_py

                with ThreadPoolExecutor(max_workers=min(4, (os.cpu_count() or 4))) as executor:
                    futures = []
                    for start in range(0, len(catalog_data), chunk_size):
                        end = min(len(catalog_data), start + chunk_size)
                        futures.append(executor.submit(_project_chunk, start, end))
                    for f in futures:
                        f.result()

                keep = []
                for i, o in enumerate(catalog_data):
                    xi = float(px[i]); yi = float(py[i])

                    # Top-left frame used for drawing (matches OSD/tile frame)
                    y_tl = (float(image_height) - yi - 1.0) if (flip_y and image_height is not None) else yi
                    x_tl = xi

                    # Bottom-left (FITS-like) readout, if needed
                    y_bl = (float(image_height) - 1.0 - y_tl) if image_height is not None else np.nan
                    x_bl = x_tl

                    in_bounds = (
                        np.isfinite(x_tl) and np.isfinite(y_tl) and
                        image_width is not None and image_height is not None and
                        (0.0 <= x_tl < float(image_width)) and (0.0 <= y_tl < float(image_height))
                    )

                    if in_bounds:
                        o['x'] = x_tl
                        o['y'] = y_tl

                        o['x_bottom_left'] = x_bl
                        o['y_bottom_left'] = y_bl
                        keep.append(True)
                    else:
                        keep.append(False)

                row_indices = [ri for ri, k in zip(row_indices, keep) if k]
                catalog_data = [o for o, k in zip(catalog_data, keep) if k]
                print(f"WCS conversion kept {len(catalog_data)} objects in-bounds")
            except Exception as e:
                print(f"WCS conversion failed: {e}")
                for o in catalog_data:
                    o['x'] = np.nan; o['y'] = np.nan
                    o['x_bottom_left'] = np.nan; o['y_bottom_left'] = np.nan
        else:
            if image_wcs is None or not getattr(image_wcs, 'has_celestial', False):
                print("No valid WCS; marking x/y as NaN")
            for o in catalog_data:
                o['x'] = np.nan; o['y'] = np.nan
                o['x_bottom_left'] = np.nan; o['y_bottom_left'] = np.nan

        if full_rows_data is not None and full_column_names:
            try:
                for obj, row_idx in zip(catalog_data, row_indices):
                    full_row = full_rows_data[row_idx]
                    _attach_row_columns(obj, full_row, full_column_names)
            except Exception:
                pass

        print(f"Final loaded object count for {catalog_name}: {len(catalog_data)}")
        for obj in catalog_data:
            obj['x'] = obj['x']+1
            obj['y'] = obj['y']+1
            obj['x_bottom_left'] = obj['x_bottom_left']+1
            obj['y_bottom_left'] = obj['y_bottom_left']+1
        return catalog_data

    except Exception as e:
        print(f"Error loading catalog {catalog_name}: {e}")
        import traceback; print(traceback.format_exc())
        return []

        
def create_display_rgb(r_data, g_data, b_data, stretch_class=None, 
                      q_min=RGB_DISPLAY_DEFAULT_Q_MIN, q_max=RGB_DISPLAY_DEFAULT_Q_MAX, 
                      panel_type=RGB_PANEL_TYPE_DEFAULT, source_index=0):
    """
    Creates an RGB image for display using scaling that matches your original astronomical code.
    
    Parameters:
    - r_data, g_data, b_data: Input data arrays (order: F814W, F555W, F438W for HST)
    - stretch_class: Ignored, kept for compatibility
    - q_min, q_max: Percentile cuts for scaling
    - panel_type: "hst", "nircam", "miri", or "default" for instrument-specific scaling
    - source_index: Used to determine which max percentile values to use (0 for first source, others for rest)
    
    Returns:
    - RGB image as uint8 array ready for display
    """
    
    if r_data is None and g_data is None and b_data is None:
        return None
    
    # Find reference shape
    ref_shape = next((d.shape for d in [r_data, g_data, b_data] if d is not None), None)
    if ref_shape is None:
        return None

    # Initialize RGB image - note the shape order matches your original
    rgb_image = np.zeros((ref_shape[1], ref_shape[0], RGB_IMAGE_CHANNELS), dtype=np.float32)
    
    # Handle different panel types with different scaling approaches
    if panel_type.lower() == RGB_PANEL_TYPE_HST:
        # HST-specific scaling - EXACTLY matching your original code
        # Your original: hst_rgb order is [F438W, F555W, F814W] (indices 0, 1, 2)
        # Your mapping: r_data=F814W, g_data=F555W, b_data=F438W
        hst_rgb = [b_data, g_data, r_data]  # Reorder to match your original [F438W, F555W, F814W]
        
        # Calculate max values exactly like your original code
        max_hst2 = np.percentile(hst_rgb[2], RGB_DISPLAY_HST_FIRST_SOURCE_MAX_PERCENTILE)  # F814W
        max_hst1 = np.percentile(hst_rgb[1], RGB_DISPLAY_HST_FIRST_SOURCE_MAX_PERCENTILE)  # F555W  
        max_hst0 = np.percentile(hst_rgb[0], RGB_DISPLAY_HST_FIRST_SOURCE_MAX_PERCENTILE)  # F438W

        # Red channel (gets F814W data)
        if hst_rgb[2] is not None:
            channel_copy = hst_rgb[2].astype(np.float32, copy=True)
            channel_copy[np.isinf(channel_copy)] = np.nan
            channel_copy[np.isnan(channel_copy)] = RGB_DISPLAY_NAN_REPLACEMENT_VALUE
            rgb_image[:, :, RGB_CHANNEL_RED] = linear(channel_copy, 
                                                     scale_min=np.percentile(channel_copy, RGB_DISPLAY_HST_MIN_PERCENTILE), 
                                                     scale_max=max_hst2)
        
        # Green channel (gets F555W data)  
        if hst_rgb[1] is not None:
            channel_copy = hst_rgb[1].astype(np.float32, copy=True)
            channel_copy[np.isinf(channel_copy)] = np.nan
            channel_copy[np.isnan(channel_copy)] = RGB_DISPLAY_NAN_REPLACEMENT_VALUE
            rgb_image[:, :, RGB_CHANNEL_GREEN] = linear(channel_copy, 
                                                       scale_min=np.percentile(channel_copy, RGB_DISPLAY_HST_MIN_PERCENTILE), 
                                                       scale_max=max_hst1)
        
        # Blue channel (gets F438W data)
        if hst_rgb[0] is not None:
            channel_copy = hst_rgb[0].astype(np.float32, copy=True)
            channel_copy[np.isinf(channel_copy)] = np.nan
            channel_copy[np.isnan(channel_copy)] = RGB_DISPLAY_NAN_REPLACEMENT_VALUE
            rgb_image[:, :, RGB_CHANNEL_BLUE] = linear(channel_copy, 
                                                      scale_min=np.percentile(channel_copy, RGB_DISPLAY_HST_MIN_PERCENTILE), 
                                                      scale_max=max_hst0)
            
    elif panel_type.lower() == RGB_PANEL_TYPE_NIRCAM:
        # NIRCam scaling - matching your original approach
        # Order: F360M (r), F335M (g), F300M (b)
        nircam_rgb = [b_data, g_data, r_data]  # Reorder to match [F300M, F335M, F360M]
        
        # Calculate max values for NIRCam
        max_nircam2 = np.percentile(nircam_rgb[2], RGB_DISPLAY_NIRCAM_MAX_PERCENTILE)  # F360M
        max_nircam1 = np.percentile(nircam_rgb[1], RGB_DISPLAY_NIRCAM_MAX_PERCENTILE)  # F335M
        max_nircam0 = np.percentile(nircam_rgb[0], RGB_DISPLAY_NIRCAM_MAX_PERCENTILE)  # F300M
        print(max_nircam2,max_nircam1,max_nircam0)
        
        # Apply scaling: R gets F360M, G gets F335M, B gets F300M
        if nircam_rgb[2] is not None:  # F360M -> Red
            channel_copy = nircam_rgb[2].astype(np.float32, copy=True)
            # channel_copy[np.isinf(channel_copy)] = np.nan
            # channel_copy[np.isnan(channel_copy)] = RGB_DISPLAY_NAN_REPLACEMENT_VALUE
            rgb_image[:, :, RGB_CHANNEL_RED] = linear(channel_copy, 
                                                     scale_min=np.percentile(channel_copy, RGB_DISPLAY_NIRCAM_MIN_PERCENTILE), 
                                                     scale_max=max_nircam2)
        
        if nircam_rgb[1] is not None:  # F335M -> Green
            channel_copy = nircam_rgb[1].astype(np.float32, copy=True)
            # channel_copy[np.isinf(channel_copy)] = np.nan
            # channel_copy[np.isnan(channel_copy)] = RGB_DISPLAY_NAN_REPLACEMENT_VALUE
            rgb_image[:, :, RGB_CHANNEL_GREEN] = linear(channel_copy, 
                                                       scale_min=np.percentile(channel_copy, RGB_DISPLAY_NIRCAM_MIN_PERCENTILE), 
                                                       scale_max=max_nircam1)
        
        if nircam_rgb[0] is not None:  # F300M -> Blue
            channel_copy = nircam_rgb[0].astype(np.float32, copy=True)
            # channel_copy[np.isinf(channel_copy)] = np.nan
            # channel_copy[np.isnan(channel_copy)] = RGB_DISPLAY_NAN_REPLACEMENT_VALUE
            rgb_image[:, :, RGB_CHANNEL_BLUE] = linear(channel_copy, 
                                                      scale_min=np.percentile(channel_copy, RGB_DISPLAY_NIRCAM_MIN_PERCENTILE), 
                                                      scale_max=max_nircam0)
            
    elif panel_type.lower() == RGB_PANEL_TYPE_MIRI:
        # MIRI scaling - matching your original approach  
        # Order: F2100W (r), F1000W (g), F770W (b)
        miri_rgb = [b_data, g_data, r_data]  # Reorder to match [F770W, F1000W, F2100W]
        
        # Apply scaling: R gets F2100W, G gets F1000W, B gets F770W
        if miri_rgb[2] is not None:  # F2100W -> Red
            channel_copy = miri_rgb[2].astype(np.float32, copy=True)
            channel_copy[np.isinf(channel_copy)] = np.nan
            channel_copy[np.isnan(channel_copy)] = RGB_DISPLAY_NAN_REPLACEMENT_VALUE
            rgb_image[:, :, RGB_CHANNEL_RED] = linear(channel_copy, 
                                                     scale_min=np.percentile(channel_copy, RGB_DISPLAY_MIRI_MIN_PERCENTILE), 
                                                     scale_max=np.percentile(channel_copy, RGB_DISPLAY_MIRI_MAX_PERCENTILE))
        
        if miri_rgb[1] is not None:  # F1000W -> Green
            channel_copy = miri_rgb[1].astype(np.float32, copy=True)
            channel_copy[np.isinf(channel_copy)] = np.nan
            channel_copy[np.isnan(channel_copy)] = RGB_DISPLAY_NAN_REPLACEMENT_VALUE
            rgb_image[:, :, RGB_CHANNEL_GREEN] = linear(channel_copy, 
                                                       scale_min=np.percentile(channel_copy, RGB_DISPLAY_MIRI_MIN_PERCENTILE), 
                                                       scale_max=np.percentile(channel_copy, RGB_DISPLAY_MIRI_MAX_PERCENTILE))
        
        if miri_rgb[0] is not None:  # F770W -> Blue
            channel_copy = miri_rgb[0].astype(np.float32, copy=True)
            channel_copy[np.isinf(channel_copy)] = np.nan
            channel_copy[np.isnan(channel_copy)] = RGB_DISPLAY_NAN_REPLACEMENT_VALUE
            rgb_image[:, :, RGB_CHANNEL_BLUE] = linear(channel_copy, 
                                                      scale_min=np.percentile(channel_copy, RGB_DISPLAY_MIRI_MIN_PERCENTILE), 
                                                      scale_max=np.percentile(channel_copy, RGB_DISPLAY_MIRI_MAX_PERCENTILE))
            
    else:
        # Default scaling for other cases
        channels = [r_data, g_data, b_data]
        
        for i, data_channel in enumerate(channels):
            if data_channel is None:
                continue
                
            if data_channel.shape != ref_shape:
                continue
            
            # Clean the data
            channel_copy = data_channel.astype(np.float32, copy=True)
            channel_copy[np.isinf(channel_copy)] = np.nan
            channel_copy[np.isnan(channel_copy)] = RGB_DISPLAY_NAN_REPLACEMENT_VALUE
            
            if not np.any(np.isfinite(channel_copy)) or np.all(channel_copy == 0):
                continue
            
            # Use provided percentiles
            scale_min = np.percentile(channel_copy, q_min)
            scale_max = np.percentile(channel_copy, q_max)
            
            # Apply linear scaling
            scaled_channel = linear(channel_copy, scale_min=scale_min, scale_max=scale_max)
            rgb_image[:, :, i] = scaled_channel

    # Convert to 8-bit image for display
    return (rgb_image * RGB_DISPLAY_OUTPUT_SCALE_FACTOR).astype(np.uint8)
# Function to add "Data N/A" text to an axes
def plot_data_na(ax, title=""):
    ax.text(0.5, 0.5, "Data N/A", ha='center', va='center', fontsize=10, color='#bbbbbb')
    ax.set_title(title, fontsize=9, color='lightgray', pad=4)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_facecolor('#2c2c2c')
    for spine in ax.spines.values():
        spine.set_edgecolor('#444444')


def _array_has_finite_pixels(data):
    """Return True when a cutout still has at least one finite pixel."""
    if data is None:
        return False
    arr = np.asarray(data)
    return arr.size > 0 and bool(np.isfinite(arr).any())




# Add this import at the top of your main.py file with other imports
from astropy.nddata.utils import NoOverlapError


_RGB_INDEX_LOCK = threading.Lock()
_RGB_INDEX_MEMORY: dict[str, list[str]] = {}
_RGB_INDEX_SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".ipynb_checkpoints",
    "uploads", "sample_data", ".config", ".cache",
}
_RGB_OTHER_GALAXY_RE = re.compile(
    r"(?:^|[^a-z0-9])(ngc|ic|ugc|eso|pgc|arp|m)\s*0*(\d+)",
    re.IGNORECASE,
)


def _rgb_index_key(galaxy_tokens: list[str]) -> str:
    return "|".join(sorted({tok.lower() for tok in galaxy_tokens if tok})) or "all"


def _rgb_index_path(key: str) -> Path:
    root = Path(os.environ.get("NELOURA_RUNTIME_DIR", str(Path.home() / ".neloura")))
    safe = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")[:80] or "all"
    return root / f"rgb_file_index_{safe}.json"


def _rgb_dir_is_other_galaxy(dirname: str, galaxy_tokens: list[str]) -> bool:
    if not galaxy_tokens:
        return False
    low = dirname.lower()
    if any(tok in low for tok in galaxy_tokens):
        return False
    return _RGB_OTHER_GALAXY_RE.search(low) is not None


def _rgb_walk_fits(base_search_path: str, galaxy_tokens: list[str]) -> list[str]:
    root = Path(base_search_path)
    if not root.exists():
        return []
    found: list[str] = []
    visited: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=True):
        real = os.path.realpath(dirpath)
        if real in visited:
            dirnames[:] = []
            continue
        visited.add(real)
        dirnames[:] = [
            name for name in dirnames
            if name.lower() not in _RGB_INDEX_SKIP_DIRS
            and not name.startswith(".")
            and not _rgb_dir_is_other_galaxy(name, galaxy_tokens)
        ]
        for filename in filenames:
            if filename.lower().endswith((".fits", ".fits.gz")):
                found.append(os.path.join(dirpath, filename))
    return found


def _rgb_indexed_fits(base_search_path: str, galaxy_tokens: list[str]) -> list[str]:
    """Colab-only file list. One walk, then lookups for every RGB filter."""
    key = _rgb_index_key(galaxy_tokens)
    with _RGB_INDEX_LOCK:
        cached = _RGB_INDEX_MEMORY.get(key)
        if cached is not None:
            return cached
        path = _rgb_index_path(key)
        if path.is_file():
            try:
                payload = json.loads(path.read_text())
                files = [item for item in payload.get("files", []) if isinstance(item, str)]
                if files and payload.get("root") == str(Path(base_search_path).resolve()):
                    _RGB_INDEX_MEMORY[key] = files
                    print(f"RGB index: loaded {len(files)} FITS files from {path.name}")
                    return files
            except Exception as exc:
                print(f"RGB index: ignoring unreadable cache {path}: {exc}")
        print(f"RGB index: scanning {base_search_path} once for {key}")
        files = _rgb_walk_fits(base_search_path, galaxy_tokens)
        if not files:
            print("RGB index: no FITS files found; the next Show RGB will scan again")
            return files
        _RGB_INDEX_MEMORY[key] = files
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({
                "root": str(Path(base_search_path).resolve()),
                "files": files,
            }))
        except Exception as exc:
            print(f"RGB index: could not save cache: {exc}")
        print(f"RGB index: recorded {len(files)} FITS files")
        return files


def _find_and_extract_cutout_via_glob(
    base_search_path: str,
    filter_identifiers: list[str],
    ra: float,
    dec: float,
    cutout_size_arcsec: float,
    display_filter_name: str,
    exclude_patterns: list[str] = None,
    galaxy_name: str | None = None,
    preferred_path: str | None = None,
    hdu_index: int | None = None,
    muse_file: bool = False,
):
    """
    Finds a FITS file using glob patterns and extracts cutout data.
    - Recursively searches under base_search_path (files/**)
    - If galaxy_name is provided, only considers files whose path includes a matching galaxy token
      (handles variants like 'ngc628', 'ngc0628', 'ngc628mosaic', etc.)
    """
    import re

    if exclude_patterns is None:
        exclude_patterns = []
    ha_search = str(display_filter_name or "").strip().upper() in {"HA", "H-ALPHA", "HALPHA"}
    if ha_search:
        filter_identifiers = _rgb_sanitize_ha_identifiers(filter_identifiers)

    def build_galaxy_tokens(name: str) -> list[str]:
        if not name:
            return []
        g = name.strip().lower()
        if not g or g in ("unknown", "unknowngalaxy"):
            return []
        base = re.sub(r'[\s_\-]+', '', g)
        tokens = {g, base}
        m = re.match(r'([a-z]+)\s*0*(\d+)', base)
        if m:
            prefix, digits = m.group(1), m.group(2)
            tokens.add(f"{prefix}{digits}")             # ngc628
            tokens.add(f"{prefix}{digits.zfill(4)}")    # ngc0628
            tokens.add(f"{prefix}0{digits}")            # ngc0628 (single zero variant)
        return list(tokens)

    galaxy_tokens = build_galaxy_tokens(galaxy_name) if galaxy_name else []

    matching_files = []
    # Production glob is case-sensitive on Linux, so lowercase needles like
    # "f148" miss AstroSat files named "NGC0300_F148_...fits". Match the same
    # way available-filter listing does: walk files and compare in lowercase.
    indexed = (
        _rgb_indexed_fits(base_search_path, galaxy_tokens)
        if _NELOURA_IS_COLAB
        else _rgb_walk_fits(base_search_path, galaxy_tokens)
    )
    if muse_file:
        for file_path in indexed:
            filename = os.path.basename(file_path).lower()
            norm_path = str(file_path).replace("\\", "/").lower()
            if "/files/uploads/" in norm_path or "/uploads/" in norm_path:
                continue
            if not _rgb_is_muse_file(file_path):
                continue
            if any(excl.lower() in filename or excl.lower() in norm_path for excl in exclude_patterns):
                print(f"Cutout [{display_filter_name}]: Excluding {file_path} (matches exclude pattern)")
                continue
            matching_files.append(file_path)
        matching_files.sort(key=lambda path: (0 if "_maps" in os.path.basename(path).lower() else 1, path.lower()))
    else:
        for ident in filter_identifiers:
            ident_lower = ident.lower()
            for file_path in indexed:
                filename = os.path.basename(file_path).lower()
                norm_path = str(file_path).replace("\\", "/").lower()
                if "/files/uploads/" in norm_path or "/uploads/" in norm_path:
                    continue
                if ident_lower not in filename and ident_lower not in norm_path:
                    continue
                if ha_search and not _rgb_is_ha_map_file(file_path):
                    continue
                if any(excl.lower() in filename or excl.lower() in norm_path for excl in exclude_patterns):
                    print(f"Cutout [{display_filter_name}]: Excluding {file_path} (matches exclude pattern)")
                    continue
                matching_files.append(file_path)
        if ha_search:
            matching_files.sort(
                key=lambda path: (
                    0 if any(token in os.path.basename(path).lower() for token in ("ha-img", "ha_img")) else 1,
                    path.lower(),
                )
            )
    if preferred_path and os.path.isfile(preferred_path):
        preferred_low = str(preferred_path).replace("\\", "/").lower()
        if any(ident.lower() in preferred_low for ident in filter_identifiers) and (
            not galaxy_tokens or any(tok in preferred_low for tok in galaxy_tokens)
        ) and (not ha_search or _rgb_is_ha_map_file(preferred_path)):
            matching_files.insert(0, preferred_path)

    # Deduplicate while preserving order
    matching_files = list(dict.fromkeys(matching_files))

    # If galaxy_name provided, strictly restrict to that galaxy using any token
    if galaxy_tokens:
        galaxy_only = [f for f in matching_files if any(tok in f.lower() for tok in galaxy_tokens)]
        if not galaxy_only:
            print(f"Cutout [{display_filter_name}]: No FITS file found for galaxy='{galaxy_name}' using identifiers {filter_identifiers}")
            return None, None
        matching_files = galaxy_only

    if not matching_files:
        excluded_info = f" (after excluding patterns: {exclude_patterns})" if exclude_patterns else ""
        print(f"Cutout [{display_filter_name}]: No FITS file found using identifiers {filter_identifiers} in {base_search_path}{excluded_info}")
        return None, None

    # When galaxy_name is unknown, many FITS files across different galaxies can match a filter identifier.
    # Previously we picked the "first match" and returned immediately on NoOverlap, which causes all channels
    # to fail if that first file belongs to a different galaxy. Instead, try multiple candidates until one overlaps.
    candidates = matching_files if RGB_USE_FIRST_MATCH else list(reversed(matching_files))
    max_try = min(len(candidates), int(os.getenv("RGB_CUTOUT_MAX_CANDIDATES", "40")))

    for idx_file, fits_file_path in enumerate(candidates[:max_try]):
        print(f"Cutout [{display_filter_name}]: Trying FITS file {fits_file_path} ({idx_file+1}/{max_try})")
        try:
            with fits.open(fits_file_path) as hdul:
                any_image_hdu = False
                if hdu_index is None:
                    hdu_indices = range(len(hdul))
                else:
                    requested_hdu = int(hdu_index)
                    hdu_indices = [requested_hdu] if 0 <= requested_hdu < len(hdul) else []
                for hdu_idx in hdu_indices:
                    hdu = hdul[hdu_idx]
                    if hdu.data is None or not hasattr(hdu.data, 'shape') or len(hdu.data.shape) < 2:
                        continue
                    any_image_hdu = True
                    try:
                        header = hdu.header.copy()
                        if any(tag.upper() in display_filter_name.upper() for tag in RGB_WCS_PREP_FILTERS):
                            header = _prepare_jwst_header_for_wcs(header)

                        wcs = WCS(header)
                        if RGB_SKIP_NON_CELESTIAL_WCS and not wcs.has_celestial:
                            continue

                        image_data_full = hdu.data
                        if image_data_full.ndim == 3:
                            image_data_full = image_data_full[0, :, :]
                        elif image_data_full.ndim == 4:
                            image_data_full = image_data_full[0, 0, :, :]
                        elif image_data_full.ndim != 2:
                            continue

                        if np.isnan(ra) or np.isinf(ra) or np.isnan(dec) or np.isinf(dec):
                            print(f"Cutout [{display_filter_name}]: Invalid RA/Dec ({ra}, {dec}). Cannot create cutout.")
                            return None, None

                        target_coord = SkyCoord(ra=ra*u.deg, dec=dec*u.deg, frame='icrs')
                        try:
                            px, py = wcs.world_to_pixel(target_coord)
                            if not (np.isfinite(px) and np.isfinite(py)):
                                continue
                        except Exception:
                            continue

                        try:
                            cutout_obj = Cutout2D(
                                image_data_full,
                                target_coord,
                                cutout_size_arcsec * u.arcsec,
                                wcs=wcs,
                                mode=RGB_CUTOUT_MODE,
                                fill_value=RGB_CUTOUT_FILL_VALUE
                            )
                        except NoOverlapError:
                            # Try next HDU or next file candidate.
                            continue

                        cutout_data = cutout_obj.data.copy()
                        cutout_wcs_header = cutout_obj.wcs.to_header()
                        cutout_wcs_header['NAXIS1'] = cutout_data.shape[1]
                        cutout_wcs_header['NAXIS2'] = cutout_data.shape[0]
                        cutout_wcs_header['NAXIS'] = 2
                        print(f"Cutout [{display_filter_name}]: Success using {fits_file_path} (HDU {hdu_idx}), shape {cutout_data.shape}")
                        return cutout_data, cutout_wcs_header
                    except Exception:
                        # Keep trying other HDUs and files
                        continue

                if not any_image_hdu:
                    continue
        except FileNotFoundError:
            continue
        except Exception:
            continue

    print(f"Cutout [{display_filter_name}]: No overlapping FITS found after trying {max_try} candidate files")
    return None, None


RGB_CUTOUT_OVERRIDE_CHANNELS = (
    ("hst_r", "HST", "RED"),
    ("hst_g", "HST", "GREEN"),
    ("hst_b", "HST", "BLUE"),
    ("nircam_r", "NIRCAM", "RED"),
    ("nircam_g", "NIRCAM", "GREEN"),
    ("nircam_b", "NIRCAM", "BLUE"),
    ("miri_r", "MIRI", "RED"),
    ("miri_g", "MIRI", "GREEN"),
    ("miri_b", "MIRI", "BLUE"),
    ("ha", "HA", None),
)


def _rgb_filters_entry_parts(entry, fallback_name: str) -> tuple[list[str], str]:
    if isinstance(entry, (list, tuple)) and entry:
        raw_ids = entry[0]
        display_name = str(entry[1]) if len(entry) > 1 and entry[1] is not None else fallback_name
    else:
        raw_ids = entry
        display_name = fallback_name
    if isinstance(raw_ids, (list, tuple)):
        identifiers = [str(item) for item in raw_ids if str(item).strip()]
    elif raw_ids:
        identifiers = [str(raw_ids)]
    else:
        identifiers = []
    return identifiers, display_name


def _canonicalize_rgb_cutout_filter(value: str | None) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if "/" in raw:
        for part in raw.split("/"):
            canonical = _canonicalize_rgb_cutout_filter(part)
            if canonical:
                return canonical
    prepared = _open_rgb_prepare_filter_text(raw)
    lookup = _open_rgb_filter_lookup()
    key = _open_rgb_normalize_token(prepared)
    if key in lookup:
        return lookup[key]
    canonical = _canonical_for_filter_token(raw)
    if canonical:
        return canonical
    if raw.lower() in ("h-alpha", "halpha", "ha"):
        return "HA"
    return raw.upper()


def _rgb_cutout_default_selected_filters() -> dict[str, str]:
    selected: dict[str, str] = {}
    fallbacks = {
        "hst_r": "F814W",
        "hst_g": "F555W",
        "hst_b": "F438W",
        "nircam_r": "F360M",
        "nircam_g": "F335M",
        "nircam_b": "F300M",
        "miri_r": "F2100W",
        "miri_g": "F1000W",
        "miri_b": "F770W",
        "ha": "HA",
    }
    for key, instrument, band in RGB_CUTOUT_OVERRIDE_CHANNELS:
        if instrument == "HA":
            _ids, display_name = _rgb_filters_entry_parts(RGB_FILTERS.get("HA"), "H-alpha")
        else:
            instrument_filters = RGB_FILTERS.get(instrument, {}) if isinstance(RGB_FILTERS, dict) else {}
            _ids, display_name = _rgb_filters_entry_parts(
                instrument_filters.get(band) if isinstance(instrument_filters, dict) else None,
                fallbacks[key],
            )
        selected[key] = _canonicalize_rgb_cutout_filter(display_name) or fallbacks[key]
    return selected


def _rgb_cutout_default_identifiers(canonical: str) -> list[str]:
    wanted = _canonicalize_rgb_cutout_filter(canonical)
    identifiers: list[str] = []
    if not wanted:
        return identifiers
    for _key, instrument, band in RGB_CUTOUT_OVERRIDE_CHANNELS:
        if instrument == "HA":
            ids, display_name = _rgb_filters_entry_parts(RGB_FILTERS.get("HA"), "H-alpha")
        else:
            instrument_filters = RGB_FILTERS.get(instrument, {}) if isinstance(RGB_FILTERS, dict) else {}
            ids, display_name = _rgb_filters_entry_parts(
                instrument_filters.get(band) if isinstance(instrument_filters, dict) else None,
                wanted,
            )
        if _canonicalize_rgb_cutout_filter(display_name) == wanted:
            identifiers.extend(ids)
    return list(dict.fromkeys(identifiers))


def _rgb_sanitize_ha_identifiers(identifiers: list[str] | None) -> list[str]:
    cleaned: list[str] = []
    for item in list(identifiers or []) + list(RGB_HA_FILE_IDENTIFIERS):
        token = str(item or "").strip().lower()
        if not token or token in {"ha", "hα"}:
            continue
        cleaned.append(token)
    return list(dict.fromkeys(cleaned))


def _rgb_is_ha_map_file(path_or_name: str) -> bool:
    text = str(path_or_name or "").replace("\\", "/").lower()
    name = os.path.basename(text)
    if any(token in text for token in ("env-mask", "env_mask", "/masks/", "_mask_", "_mask.")):
        return False
    return any(token in name for token in RGB_HA_FILE_IDENTIFIERS)


def _rgb_cutout_identifiers_for_canonical(canonical: str) -> list[str]:
    wanted = _canonicalize_rgb_cutout_filter(canonical) or str(canonical or "").strip()
    identifiers: list[str] = []
    for key in _open_rgb_filter_file_keys(wanted):
        identifiers.append(key)
    identifiers.extend(_rgb_cutout_default_identifiers(wanted))
    if wanted == "HA":
        ha_ids, _display = _rgb_filters_entry_parts(RGB_FILTERS.get("HA"), "H-alpha")
        identifiers.extend(ha_ids)
        identifiers.extend(RGB_HA_FILE_IDENTIFIERS)
        return _rgb_sanitize_ha_identifiers(identifiers)
    if wanted:
        identifiers.append(str(wanted).lower())
    return list(dict.fromkeys(item for item in identifiers if item))


def _rgb_is_muse_file(path_or_name: str) -> bool:
    text = str(path_or_name or "").replace("\\", "/").lower()
    name = os.path.basename(text)
    if "muse" in text:
        return True
    if name.endswith(("_maps.fits", "_maps.fits.gz")) or "_maps." in name:
        return True
    if "logcube" in name:
        return True
    return False


def _rgb_muse_image_hdus(fits_path: str) -> list[dict[str, object]]:
    hdus: list[dict[str, object]] = []
    try:
        with fits.open(fits_path, memmap=True, lazy_load_hdus=True, do_not_scale_image_data=True) as hdul:
            for index, hdu in enumerate(hdul):
                header = getattr(hdu, "header", None)
                if header is None:
                    continue
                try:
                    naxis = int(header.get("NAXIS") or 0)
                except Exception:
                    naxis = 0
                if naxis < 2:
                    continue
                extname = str(header.get("EXTNAME") or "").strip()
                if not extname:
                    extname = "PRIMARY" if index == 0 else f"HDU {index}"
                hdus.append({
                    "index": index,
                    "name": extname,
                    "naxis": naxis,
                })
    except Exception as exc:
        print(f"RGB Cutouts: could not read MUSE HDUs from {fits_path}: {exc}")
    return hdus


def _rgb_muse_default_hdu(hdus: list[dict[str, object]], prefer_ha: bool = False) -> int | None:
    if not hdus:
        return None
    named = [(entry, str(entry.get("name") or "").upper()) for entry in hdus]
    if prefer_ha:
        for entry, name in named:
            if "HA6562" in name and "FLUX" in name and "ERR" not in name:
                return int(entry["index"])
        for entry, name in named:
            if "HA" in name and "FLUX" in name and "ERR" not in name:
                return int(entry["index"])
    for entry, name in named:
        if name.endswith("_FLUX") and "ERR" not in name and int(entry.get("naxis") or 0) == 2:
            return int(entry["index"])
    for entry in hdus:
        if int(entry.get("naxis") or 0) == 2:
            return int(entry["index"])
    return int(hdus[0]["index"])


def _rgb_cutout_muse_info(galaxy_name: str) -> dict[str, object] | None:
    galaxy = str(galaxy_name or "").strip()
    if not galaxy or galaxy.lower() in ("unknown", "unknowngalaxy"):
        return None
    galaxy_keys = _open_rgb_galaxy_variants(galaxy)
    matches: list[str] = []
    for rec in _open_rgb_file_index():
        rec_rel = str(rec.get("rel") or "")
        rel_lower = str(rec.get("rel_lower") or "")
        if any(token in rel_lower for token in _GALAXY_FILTER_SKIP_TOKENS):
            continue
        if "/uploads/" in f"/{rel_lower}":
            continue
        rel_norm = str(rec.get("rel_norm") or "")
        if galaxy_keys and not _rel_matches_galaxy(rec_rel, rel_norm, galaxy, galaxy_keys):
            continue
        full_path = str(Path(FILES_DIRECTORY) / rec_rel)
        if _rgb_is_muse_file(rec_rel) or _rgb_is_muse_file(full_path):
            matches.append(full_path)
    if not matches:
        return None
    matches.sort(key=lambda path: (0 if "_maps" in os.path.basename(path).lower() else 1, path.lower()))
    chosen = matches[0]
    hdus = _rgb_muse_image_hdus(chosen)
    if not hdus:
        return None
    return {
        "path": chosen,
        "hdus": hdus,
        "default_hdu": _rgb_muse_default_hdu(hdus),
        "ha_hdu": _rgb_muse_default_hdu(hdus, prefer_ha=True),
    }


def _rgb_cutout_available_filters(galaxy_name: str) -> list[dict[str, object]]:
    galaxy = str(galaxy_name or "").strip()
    if not galaxy or galaxy.lower() in ("unknown", "unknowngalaxy"):
        return []
    galaxy_keys = _open_rgb_galaxy_variants(galaxy)
    found: dict[str, dict[str, object]] = {}
    for rec in _open_rgb_file_index():
        rec_rel = str(rec.get("rel") or "")
        rel_lower = str(rec.get("rel_lower") or "")
        if any(token in rel_lower for token in _GALAXY_FILTER_SKIP_TOKENS):
            continue
        if "/uploads/" in f"/{rel_lower}":
            continue
        rel_norm = str(rec.get("rel_norm") or "")
        if galaxy_keys and not _rel_matches_galaxy(rec_rel, rel_norm, galaxy, galaxy_keys):
            continue
        filename = Path(rec_rel).name
        filename_lower = filename.lower()
        filters = _filters_in_filename(filename)
        if any(token in filename_lower for token in ("ha-img", "ha_img", "halpha", "h-alpha")) or filters == ["HA"]:
            filter_name = "HA"
        elif len(filters) == 1:
            filter_name = _canonicalize_rgb_cutout_filter(filters[0]) or str(filters[0])
        else:
            continue
        if filter_name in found:
            continue
        found[filter_name] = {
            "filter": filter_name,
            "label": "H-alpha" if filter_name == "HA" else filter_name,
            "wavelength": _filter_sort_wavelength(filter_name),
        }
    muse_info = _rgb_cutout_muse_info(galaxy)
    if muse_info and "MUSE" not in found:
        found["MUSE"] = {
            "filter": "MUSE",
            "label": "MUSE",
            "wavelength": 0.65,
            "hdus": muse_info["hdus"],
            "default_hdu": muse_info["default_hdu"],
            "ha_hdu": muse_info["ha_hdu"],
        }
    entries = list(found.values())
    entries.sort(key=lambda entry: (float(entry["wavelength"]), str(entry["label"]).lower()))
    return entries


RGB_CUTOUT_PANEL_CHANNEL_GROUPS = (
    ("hst_r", "hst_g", "hst_b"),
    ("nircam_r", "nircam_g", "nircam_b"),
    ("miri_r", "miri_g", "miri_b"),
    ("ha",),
)


def _rgb_cutout_available_filter_names(available_filters) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for entry in available_filters or []:
        raw = entry.get("filter") if isinstance(entry, dict) else entry
        name = _canonicalize_rgb_cutout_filter(raw) or str(raw or "").strip()
        if not name:
            continue
        key = name.upper()
        if key in seen:
            continue
        seen.add(key)
        names.append(name)
    return names


def _rgb_cutout_match_available_filter(canonical, available_names: list[str]) -> str | None:
    wanted = _canonicalize_rgb_cutout_filter(canonical) or str(canonical or "").strip()
    if not wanted:
        return None
    lookup = {str(name).upper(): name for name in available_names}
    if wanted.upper() in lookup:
        return lookup[wanted.upper()]
    if wanted.upper() in ("F438W", "F435W"):
        for alias in ("F438W", "F435W"):
            if alias in lookup:
                return lookup[alias]
    return None


def _rgb_cutout_restrict_selected_filters(selected_filters, available_filters) -> dict[str, str]:
    """Keep selected filters only when that galaxy actually has the files."""
    next_selected = dict(selected_filters or {})
    available_names = _rgb_cutout_available_filter_names(available_filters)
    if not available_names:
        return next_selected

    for group in RGB_CUTOUT_PANEL_CHANNEL_GROUPS:
        used: set[str] = set()
        missing: list[str] = []
        for key in group:
            matched = _rgb_cutout_match_available_filter(next_selected.get(key), available_names)
            if matched:
                next_selected[key] = matched
                used.add(matched.upper())
            else:
                missing.append(key)
        if not missing:
            continue
        unused = [name for name in available_names if name.upper() not in used]
        pool = unused or list(available_names)
        if group == ("ha",) and any(name.upper() == "HA" for name in available_names):
            ranked = ["HA"] + [name for name in pool if name.upper() != "HA"]
        elif len(group) == 3:
            ranked = sorted(pool, key=lambda name: _filter_sort_wavelength(name), reverse=True)
        else:
            ranked = list(pool)
        for key in missing:
            pick = next((name for name in ranked if name.upper() not in used), None)
            if pick is None and ranked:
                pick = ranked[0]
            if not pick:
                continue
            next_selected[key] = pick
            used.add(pick.upper())
            ranked = [name for name in ranked if name.upper() != pick.upper()] or ranked
    return next_selected


def _rgb_cutout_default_label(canonical: str) -> str:
    value = str(canonical or "").strip()
    if not value:
        return ""
    return "H-alpha" if value.upper() == "HA" else value


def _rgb_cutout_override_float(value, default, minimum: float, maximum: float) -> float:
    fallback = float(default)
    if value is None or value == "":
        return fallback
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if not np.isfinite(number):
        return fallback
    return float(min(max(number, minimum), maximum))


def _rgb_cutout_override_color(value, default: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return str(default)
    try:
        from matplotlib.colors import is_color_like
        if is_color_like(raw):
            return raw
    except Exception:
        pass
    return str(default)


def _rgb_cutout_override_label(value, default: str) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        return str(default or "")
    return text[:40]


RGB_CUTOUT_PANEL_IDS = ("hst", "nircam", "miri", "ha")
RGB_CUTOUT_PANEL_DEFAULT_TITLES = {
    "hst": RGB_HST_SHORT_TITLE,
    "nircam": RGB_NIRCAM_SHORT_TITLE,
    "miri": RGB_MIRI_SHORT_TITLE,
    "ha": RGB_HA_SHORT_TITLE,
}
RGB_CUTOUT_PANEL_ALIASES = {
    "hst": "hst",
    "nircam": "nircam",
    "miri": "miri",
    "ha": "ha",
    "halpha": "ha",
    "h-alpha": "ha",
    "h_alpha": "ha",
}


def _rgb_cutout_panel_order(value) -> list[str]:
    default = list(RGB_CUTOUT_PANEL_IDS)
    raw = str(value or "").strip()
    if not raw:
        return default
    ordered = []
    for part in raw.replace(";", ",").split(","):
        key = RGB_CUTOUT_PANEL_ALIASES.get(str(part or "").strip().lower())
        if key and key not in ordered:
            ordered.append(key)
    for key in default:
        if key not in ordered:
            ordered.append(key)
    return ordered


def _rgb_cutout_panel_titles(overrides: dict | None = None) -> dict[str, str]:
    src = overrides if isinstance(overrides, dict) else {}
    titles = {}
    for panel_id, default_title in RGB_CUTOUT_PANEL_DEFAULT_TITLES.items():
        titles[panel_id] = _rgb_cutout_override_label(src.get(panel_id), default_title)
    return titles


def _rgb_cutout_wcs_from_header(wcs_header, display_filter_name: str = ""):
    if wcs_header is None:
        return None
    try:
        header = wcs_header
        if any(tag.upper() in str(display_filter_name or "").upper() for tag in RGB_WCS_PREP_FILTERS):
            header = _prepare_jwst_header_for_wcs(header)
        wcs = WCS(header)
        if RGB_SKIP_NON_CELESTIAL_WCS and not wcs.has_celestial:
            return None
        return wcs
    except Exception as exc:
        print(f"RGB cutout WCS error for {display_filter_name}: {exc}")
        return None


def _rgb_wcs_pixel_scale_arcsec(wcs) -> float | None:
    if wcs is None:
        return None
    try:
        scales = proj_plane_pixel_scales(wcs)
        values = [abs(float(scale)) * 3600.0 for scale in scales if np.isfinite(scale)]
        if not values:
            return None
        return float(sum(values) / len(values))
    except Exception:
        return None


def _rgb_wcs_scales_close(wcs_a, wcs_b, rel_tol: float = 0.01) -> bool:
    scale_a = _rgb_wcs_pixel_scale_arcsec(wcs_a)
    scale_b = _rgb_wcs_pixel_scale_arcsec(wcs_b)
    if scale_a is None or scale_b is None:
        return False
    denom = max(scale_a, scale_b, 1e-9)
    return abs(scale_a - scale_b) / denom <= rel_tol


def _rgb_wcs_needs_align(src_wcs, ref_wcs, shape) -> bool:
    if src_wcs is None or ref_wcs is None or shape is None:
        return True
    try:
        height, width = int(shape[0]), int(shape[1])
        samples = (
            (0.0, 0.0),
            (max(width - 1, 0) / 2.0, max(height - 1, 0) / 2.0),
            (max(width - 1, 0), max(height - 1, 0)),
        )
        for x, y in samples:
            world = src_wcs.pixel_to_world_values(x, y)
            ref_xy = ref_wcs.world_to_pixel_values(world[0], world[1])
            if abs(float(ref_xy[0]) - x) > 0.5 or abs(float(ref_xy[1]) - y) > 0.5:
                return True
        return False
    except Exception:
        return True


def _regrid_rgb_channel_cutouts(channel_cutouts: dict) -> tuple[dict | None, object | None]:
    """Align R/G/B cutouts onto the finest pixel grid."""
    bands = ("r", "g", "b")
    prepared = {}
    for band in bands:
        item = channel_cutouts.get(band) or {}
        data = item.get("data")
        if data is None:
            return None, None
        prepared[band] = {"data": np.asarray(data), "wcs": item.get("wcs")}

    scored = []
    for band in bands:
        scale = _rgb_wcs_pixel_scale_arcsec(prepared[band]["wcs"])
        scored.append((scale if scale is not None else -1.0, band))
    known = [item for item in scored if item[0] > 0]
    ref_band = min(known, key=lambda item: item[0])[1] if known else "r"
    ref = prepared[ref_band]
    ref_data = ref["data"]
    ref_wcs = ref["wcs"]
    aligned = {ref_band: ref_data}

    for band in bands:
        if band == ref_band:
            continue
        src = prepared[band]
        src_data = src["data"]
        src_wcs = src["wcs"]
        same_shape = src_data.shape == ref_data.shape
        if (
            same_shape
            and src_wcs is not None
            and ref_wcs is not None
            and _rgb_wcs_scales_close(src_wcs, ref_wcs)
            and not _rgb_wcs_needs_align(src_wcs, ref_wcs, src_data.shape)
        ):
            aligned[band] = src_data
            continue
        if src_wcs is None or ref_wcs is None:
            if same_shape:
                aligned[band] = src_data
                continue
            print(f"RGB regrid: missing WCS for {band}-band; cannot align shapes {src_data.shape} -> {ref_data.shape}")
            return None, None
        try:
            reprojected, _footprint = reproject_interp(
                (src_data.astype(np.float32), src_wcs),
                ref_wcs,
                shape_out=ref_data.shape,
                order=1,
            )
            aligned[band] = np.array(reprojected, copy=True)
            print(
                f"RGB regrid: {band}-band {src_data.shape} -> {ref_data.shape} "
                f"using {ref_band}-band as finest grid"
            )
        except Exception as exc:
            print(f"RGB regrid failed for {band}-band: {exc}")
            return None, None
    return aligned, ref_wcs


@app.get("/generate-rgb-cutouts/")
async def generate_rgb_cutouts(
    request: Request,
    ra: float,
    dec: float,
    catalog_name: str,
    galaxy_name: str = Query("UnknownGalaxy"),
    hst_r: str | None = Query(None),
    hst_g: str | None = Query(None),
    hst_b: str | None = Query(None),
    nircam_r: str | None = Query(None),
    nircam_g: str | None = Query(None),
    nircam_b: str | None = Query(None),
    miri_r: str | None = Query(None),
    miri_g: str | None = Query(None),
    miri_b: str | None = Query(None),
    ha: str | None = Query(None),
    hst_r_hdu: int | None = Query(None),
    hst_g_hdu: int | None = Query(None),
    hst_b_hdu: int | None = Query(None),
    nircam_r_hdu: int | None = Query(None),
    nircam_g_hdu: int | None = Query(None),
    nircam_b_hdu: int | None = Query(None),
    miri_r_hdu: int | None = Query(None),
    miri_g_hdu: int | None = Query(None),
    miri_b_hdu: int | None = Query(None),
    ha_hdu: int | None = Query(None),
    hst_r_label: str | None = Query(None),
    hst_g_label: str | None = Query(None),
    hst_b_label: str | None = Query(None),
    nircam_r_label: str | None = Query(None),
    nircam_g_label: str | None = Query(None),
    nircam_b_label: str | None = Query(None),
    miri_r_label: str | None = Query(None),
    miri_g_label: str | None = Query(None),
    miri_b_label: str | None = Query(None),
    ha_label: str | None = Query(None),
    cutout_size: float | None = Query(None),
    marker_size: float | None = Query(None),
    marker_edge_color: str | None = Query(None),
    panel_order: str | None = Query(None),
    hst_title: str | None = Query(None),
    nircam_title: str | None = Query(None),
    miri_title: str | None = Query(None),
    ha_title: str | None = Query(None),
    hide_titles: bool = Query(False),
    title_font_size: float | None = Query(None),
):
    """
    Generates a 1x4 panel of RGB and H-alpha cutouts for a given RA/Dec.
    Uses recursive file search and restricts to files for the provided galaxy_name when available.
    """
    import re
    from pathlib import Path  # Add this line here

    BASE_FITS_PATH = FILES_DIRECTORY
    print('galaxy name provided: ',galaxy_name)
    target_galaxy_name = galaxy_name
    cutout_size_arcsec = _rgb_cutout_override_float(cutout_size, CUTOUT_SIZE_ARCSEC, 0.5, 120.0)
    marker_size_arcsec = _rgb_cutout_override_float(marker_size, RGB_MARKER_SIZE, 0.05, 30.0)
    marker_edge_color_value = _rgb_cutout_override_color(marker_edge_color, RGB_MARKER_EDGE_COLOR)
    title_font_size_value = _rgb_cutout_override_float(title_font_size, RGB_TITLE_FONT_SIZE, 6.0, 36.0)

    # RA can be represented as e.g. 184.7172 or -175.2828 (same direction modulo 360).
    # Normalize by adding 360 when RA is negative, then wrap to [0, 360).
    try:
        ra = float(ra)
        if ra < 0:
            ra = ra + 360.0
        ra = ra % 360.0
    except Exception:
        pass

    # Try to get galaxy name from catalog (works best when catalog includes a galaxy column).
    try:
        catalog_table = loaded_catalogs.get(catalog_name)
        if catalog_table is None:
            print(f"RGB Cutouts: Catalog '{catalog_name}' not in cache. Loading.")
            # Resolve uploaded catalogs too (frontend typically passes basename like "upload_foo.fits")
            base_dir = Path(".").resolve()
            catalogs_dir = Path(CATALOGS_DIRECTORY)
            try:
                name = str(catalog_name).strip()
                direct = base_dir / name
                in_catalogs = base_dir / CATALOGS_DIRECTORY / name
                in_files = base_dir / FILES_DIRECTORY / name
                in_uploads = base_dir / UPLOADS_DIRECTORY / name
                if direct.is_file():
                    catalogs_dir = base_dir
                elif in_catalogs.is_file():
                    catalogs_dir = base_dir / CATALOGS_DIRECTORY
                elif in_uploads.is_file():
                    catalogs_dir = base_dir / UPLOADS_DIRECTORY
                elif in_files.is_file():
                    catalogs_dir = base_dir / FILES_DIRECTORY
            except Exception:
                catalogs_dir = Path(CATALOGS_DIRECTORY)

            catalog_table = get_astropy_table_from_catalog(catalog_name, catalogs_dir)
            if catalog_table is not None:
                loaded_catalogs[catalog_name] = catalog_table
            else:
                print(f"RGB Cutouts: Failed to load catalog '{catalog_name}'.")
        if catalog_table is not None:
            ra_col, dec_col = None, None
            available_cols_lower = {col.lower(): col for col in catalog_table.colnames}
            for potential_ra_name in RGB_RA_COLUMN_NAMES:
                if potential_ra_name in available_cols_lower:
                    ra_col = available_cols_lower[potential_ra_name]; break
            for potential_dec_name in RGB_DEC_COLUMN_NAMES:
                if potential_dec_name in available_cols_lower:
                    dec_col = available_cols_lower[potential_dec_name]; break
            if ra_col and dec_col:
                try:
                    table_ra = np.asarray(catalog_table[ra_col].astype(float), dtype=float)
                    table_dec = np.asarray(catalog_table[dec_col].astype(float), dtype=float)
                    # Wrap catalog RA too so [-180,180] catalogs compare correctly to [0,360) inputs.
                    try:
                        table_ra = np.where(np.isfinite(table_ra), np.mod(table_ra, 360.0), table_ra)
                    except Exception:
                        pass

                    closest_idx = None
                    closest_sep_deg = None
                    try:
                        catalog_coords = SkyCoord(ra=table_ra * u.deg, dec=table_dec * u.deg, frame='icrs')
                        search_coord = SkyCoord(ra=ra * u.deg, dec=float(dec) * u.deg, frame='icrs')
                        separations = search_coord.separation(catalog_coords).deg
                        closest_idx = int(np.nanargmin(separations))
                        closest_sep_deg = float(separations[closest_idx])
                    except Exception:
                        # Fallback: planar approximation with RA wrap
                        ra_diff = table_ra - ra
                        ra_diff = np.where(ra_diff > 180, ra_diff - 360, ra_diff)
                        ra_diff = np.where(ra_diff < -180, ra_diff + 360, ra_diff)
                        distances = np.sqrt((ra_diff * np.cos(np.radians(dec)))**2 + (table_dec - dec)**2)
                        closest_idx = int(np.nanargmin(distances)) if len(distances) else None
                        closest_sep_deg = float(distances[closest_idx]) if closest_idx is not None else None

                    if closest_idx is not None and closest_sep_deg is not None:
                        tol_deg = ((cutout_size_arcsec / RGB_COORDINATE_TOLERANCE_FACTOR) / 3600.0)
                        if closest_sep_deg < tol_deg:
                            closest_obj = catalog_table[int(closest_idx)]
                            print(RGB_GALAXY_COLUMN_NAMES)
                            for gal_col_name in RGB_GALAXY_COLUMN_NAMES:
                                try:
                                    # Resolve actual case from catalog table columns (case-insensitive)
                                    lc = gal_col_name.lower()
                                    resolved_col = available_cols_lower.get(lc)
                                    if not resolved_col:
                                        continue
                                    val = closest_obj[resolved_col]
                                    cat_galaxy_name = str(val).strip()
                                    
                                    if cat_galaxy_name and cat_galaxy_name.lower() not in RGB_INVALID_GALAXY_NAMES:
                                        target_galaxy_name = cat_galaxy_name
                                        print(f"RGB Cutouts: Galaxy name from catalog ('{resolved_col}'): {target_galaxy_name}")
                                        break
                                    else:
                                        print(f"Galaxy name '{cat_galaxy_name}' was rejected")
                                except Exception as _e:
                                    continue
                            
                except Exception as cat_e:
                    print(f"RGB Cutouts: Error processing catalog for galaxy name: {cat_e}")
    except Exception as e:
        print(f"RGB Cutouts: Error loading/processing catalog '{catalog_name}': {e}")

    # Final fallback: try to infer galaxy name from:
    #  1) current FITS file in-session (best for uploaded catalogs without a galaxy column)
    #  2) catalog filename
    print('catalog name:', catalog_name)
    print('target_galaxy_name:', target_galaxy_name)
    try:
        if (target_galaxy_name=='UnknownGalaxy'):
            # 1) Infer from currently loaded image path
            try:
                session = getattr(request.state, "session", None)
                session_data = session.data if session is not None else {}
                fits_path = session_data.get("current_fits_file") or ""
                if fits_path:
                    base_name2 = Path(str(fits_path)).name.lower()
                    parent_name2 = Path(str(fits_path)).parent.name.lower()
                    # Prefer parent directory token like "ngc0628"
                    for candidate_name in [parent_name2, base_name2]:
                        m2 = re.search(r"(?<![a-z0-9])(ngc|ic|m|ugc|eso|pgc|arp)\s*0*(\d+)[a-z]*?(?=[^a-z0-9]|$)", candidate_name, re.IGNORECASE)
                        if m2:
                            prefix, digits = m2.group(1).lower(), m2.group(2)
                            if prefix in ['ngc', 'ic']:
                                target_galaxy_name = f"{prefix.upper()}{digits.zfill(4)}"
                            elif prefix == 'm':
                                target_galaxy_name = f"M{digits}"
                            else:
                                target_galaxy_name = f"{prefix.upper()}{digits}"
                            print(f"RGB Cutouts: Galaxy inferred from current FITS path: {target_galaxy_name}")
                            break
            except Exception:
                pass

        # 2) If still unknown, parse from catalog filename
        if (target_galaxy_name=='UnknownGalaxy'):
            from pathlib import Path
            base_name = Path(str(catalog_name)).name.lower()
            print('base_name after pathlib:', base_name)
            
            # Enhanced pattern to match galaxy names with optional suffixes and delimiters (e.g., ngc628c, ngc0628, ic5332a)
            # Use lookarounds so underscores/dashes/spaces or end-of-string count as boundaries
            pattern = r"(?<![a-z0-9])(ngc|ic|m|ugc|eso|pgc|arp)\s*0*(\d+)[a-z]*?(?=[^a-z0-9]|$)"
            print('searching pattern:', pattern)
            print('in base_name:', base_name)
            
            m = re.search(pattern, base_name, re.IGNORECASE)
            print('match found:', m)
            
            if m:
                print('match groups:', m.groups())
                prefix, digits = m.group(1).lower(), m.group(2)
                print('prefix:', prefix, 'digits:', digits)
                
                # Normalize the galaxy name format
                if prefix in ['ngc', 'ic']:
                    candidate = f"{prefix.upper()}{digits.zfill(4)}"  # NGC0628, IC1623
                elif prefix == 'm':
                    candidate = f"M{digits}"  # M31, M51
                else:
                    candidate = f"{prefix.upper()}{digits}"  # UGC1234, ESO137
                
                target_galaxy_name = candidate
                print(f"RGB Cutouts: Galaxy name parsed from catalog filename: {target_galaxy_name}")
            else:
                print('No regex match found')
    except Exception as e:
        print('Exception in filename parsing:', e)
        pass

    def build_galaxy_tokens(name: str) -> list[str]:
        if not name:
            return []
        g = name.strip().lower()
        if not g or g in ("unknown", "unknowngalaxy"):
            return []
        base = re.sub(r'[\s_\-]+', '', g)
        tokens = {g, base}
        m = re.match(r'([a-z]+)\s*0*(\d+)', base)
        if m:
            prefix, digits = m.group(1), m.group(2)
            tokens.add(f"{prefix}{digits}")             # ngc628
            tokens.add(f"{prefix}{digits.zfill(4)}")    # ngc0628
            tokens.add(f"{prefix}0{digits}")            # ngc0628 variant
        return list(tokens)

    print('building galaxy tokens',target_galaxy_name)
    galaxy_tokens = build_galaxy_tokens(target_galaxy_name)

    override_values = {
        "hst_r": hst_r,
        "hst_g": hst_g,
        "hst_b": hst_b,
        "nircam_r": nircam_r,
        "nircam_g": nircam_g,
        "nircam_b": nircam_b,
        "miri_r": miri_r,
        "miri_g": miri_g,
        "miri_b": miri_b,
        "ha": ha,
    }
    selected_filters = _rgb_cutout_default_selected_filters()
    override_used = {}
    for key, raw_value in override_values.items():
        canonical = _canonicalize_rgb_cutout_filter(raw_value)
        override_used[key] = bool(canonical)
        if canonical:
            selected_filters[key] = canonical
    label_overrides = {
        "hst_r": hst_r_label,
        "hst_g": hst_g_label,
        "hst_b": hst_b_label,
        "nircam_r": nircam_r_label,
        "nircam_g": nircam_g_label,
        "nircam_b": nircam_b_label,
        "miri_r": miri_r_label,
        "miri_g": miri_g_label,
        "miri_b": miri_b_label,
        "ha": ha_label,
    }
    filter_labels = {}
    for key, canonical in selected_filters.items():
        filter_labels[key] = _rgb_cutout_override_label(
            label_overrides.get(key),
            _rgb_cutout_default_label(canonical),
        )
    available_filters = _rgb_cutout_available_filters(target_galaxy_name)
    selected_filters = _rgb_cutout_restrict_selected_filters(selected_filters, available_filters)
    for key, canonical in selected_filters.items():
        filter_labels[key] = _rgb_cutout_override_label(
            label_overrides.get(key),
            _rgb_cutout_default_label(canonical),
        )
    muse_entry = next((entry for entry in available_filters if str(entry.get("filter") or "").upper() == "MUSE"), None)
    muse_hdus = list(muse_entry.get("hdus") or []) if isinstance(muse_entry, dict) else []
    muse_hdu_indexes = {int(entry.get("index")) for entry in muse_hdus if isinstance(entry, dict) and entry.get("index") is not None}
    requested_hdus = {
        "hst_r": hst_r_hdu,
        "hst_g": hst_g_hdu,
        "hst_b": hst_b_hdu,
        "nircam_r": nircam_r_hdu,
        "nircam_g": nircam_g_hdu,
        "nircam_b": nircam_b_hdu,
        "miri_r": miri_r_hdu,
        "miri_g": miri_g_hdu,
        "miri_b": miri_b_hdu,
        "ha": ha_hdu,
    }
    selected_hdus: dict[str, int] = {}
    for key, canonical in selected_filters.items():
        if str(canonical or "").upper() != "MUSE":
            continue
        requested = requested_hdus.get(key)
        if requested is not None and int(requested) in muse_hdu_indexes:
            selected_hdus[key] = int(requested)
            continue
        default_hdu = None
        if isinstance(muse_entry, dict):
            default_hdu = muse_entry.get("ha_hdu") if key == "ha" else muse_entry.get("default_hdu")
        if default_hdu is not None:
            selected_hdus[key] = int(default_hdu)
    panel_order_ids = _rgb_cutout_panel_order(panel_order)
    panel_titles = _rgb_cutout_panel_titles({
        "hst": hst_title,
        "nircam": nircam_title,
        "miri": miri_title,
        "ha": ha_title,
    })

    print(f"RGB Cutouts: Generating for RA={ra}, Dec={dec}. Target Galaxy: {target_galaxy_name}")
    print(f"RGB Cutouts: selected filters {selected_filters}")
    print(f"RGB Cutouts: panel order {panel_order_ids} titles {panel_titles}")

    fig, axes_list = plt.subplots(RGB_SUBPLOT_ROWS, RGB_SUBPLOT_COLS, figsize=(RGB_FIGURE_WIDTH, RGB_FIGURE_HEIGHT))
    # Normalize axes into a flat list of Axes for consistent indexing
    if isinstance(axes_list, np.ndarray):
        try:
            axes_list = np.ravel(axes_list).tolist()
        except Exception:
            axes_list = list(axes_list.flatten())
    else:
        axes_list = [axes_list]

    def _channel_filter_spec(channel_key: str, default_entry, fallback_name: str) -> dict:
        default_ids, default_name = _rgb_filters_entry_parts(default_entry, fallback_name)
        canonical = selected_filters.get(channel_key) or _canonicalize_rgb_cutout_filter(default_name) or fallback_name
        default_canonical = _canonicalize_rgb_cutout_filter(default_name) or fallback_name
        default_choice = canonical == default_canonical or (
            channel_key == "hst_b" and canonical in ("F438W", "F435W") and default_canonical in ("F438W", "F435W")
        )
        if not default_choice:
            identifiers = _rgb_cutout_identifiers_for_canonical(canonical)
            display_name = canonical
        else:
            identifiers = default_ids
            display_name = default_name
        if str(canonical or "").upper() == "HA" or channel_key == "ha":
            identifiers = _rgb_sanitize_ha_identifiers(identifiers)
        is_muse = str(canonical or "").upper() == "MUSE"
        return {
            "id": identifiers,
            "name": display_name,
            "canonical": canonical,
            "label": filter_labels.get(channel_key) or _rgb_cutout_default_label(canonical),
            "muse": is_muse,
            "hdu": selected_hdus.get(channel_key) if is_muse else None,
        }

    hst_filters = RGB_FILTERS.get("HST", {}) if isinstance(RGB_FILTERS, dict) else {}
    nircam_filters = RGB_FILTERS.get("NIRCAM", {}) if isinstance(RGB_FILTERS, dict) else {}
    miri_filters = RGB_FILTERS.get("MIRI", {}) if isinstance(RGB_FILTERS, dict) else {}

    panels_by_id = {
        "hst": {
            "panel_id": "hst",
            "instrument": "HST",
            "short_title": panel_titles["hst"],
            "full_title": RGB_PANEL_FULL_TITLE_TEMPLATE.format(short=panel_titles["hst"], galaxy=target_galaxy_name),
            "filters": {
                "r": _channel_filter_spec("hst_r", hst_filters.get("RED"), "F814W"),
                "g": _channel_filter_spec("hst_g", hst_filters.get("GREEN"), "F555W"),
                "b": _channel_filter_spec("hst_b", hst_filters.get("BLUE"), "F438W"),
            }
        },
        "nircam": {
            "panel_id": "nircam",
            "instrument": "NIRCAM",
            "short_title": panel_titles["nircam"],
            "full_title": RGB_PANEL_FULL_TITLE_TEMPLATE.format(short=panel_titles["nircam"], galaxy=target_galaxy_name),
            "filters": {
                "r": _channel_filter_spec("nircam_r", nircam_filters.get("RED"), "F360M"),
                "g": _channel_filter_spec("nircam_g", nircam_filters.get("GREEN"), "F335M"),
                "b": _channel_filter_spec("nircam_b", nircam_filters.get("BLUE"), "F300M"),
            }
        },
        "miri": {
            "panel_id": "miri",
            "instrument": "MIRI",
            "short_title": panel_titles["miri"],
            "full_title": RGB_PANEL_FULL_TITLE_TEMPLATE.format(short=panel_titles["miri"], galaxy=target_galaxy_name),
            "filters": {
                "r": _channel_filter_spec("miri_r", miri_filters.get("RED"), "F2100W"),
                "g": _channel_filter_spec("miri_g", miri_filters.get("GREEN"), "F1000W"),
                "b": _channel_filter_spec("miri_b", miri_filters.get("BLUE"), "F770W"),
            }
        },
        "ha": {
            "panel_id": "ha",
            "instrument": None,
            "short_title": panel_titles["ha"],
            "full_title": RGB_HA_PANEL_FULL_TITLE_TEMPLATE.format(short=panel_titles["ha"], galaxy=target_galaxy_name),
            "is_single_channel": True,
            "filters": { "ha": _channel_filter_spec("ha", RGB_FILTERS.get("HA"), "H-alpha") }
        },
    }
    plot_panels_info = []
    for ax_idx, panel_id in enumerate(panel_order_ids):
        panel = dict(panels_by_id[panel_id])
        panel["ax_idx"] = ax_idx
        plot_panels_info.append(panel)

    all_data_found_flags = {}
    panel_wcs_objects = [None] * len(axes_list)
    used_axes_indices: set[int] = set()
    current_fits = ""
    if _NELOURA_IS_COLAB:
        try:
            session = getattr(request.state, "session", None)
            if session is not None:
                current_fits = str(session.data.get("current_fits_file") or "")
        except Exception:
            current_fits = ""

    for panel_info in plot_panels_info:
        ax_idx = int(panel_info["ax_idx"]) if panel_info.get("ax_idx") is not None else 0
        # Normalize/repair index: ensure unique and within range
        if not (0 <= ax_idx < len(axes_list)) or ax_idx in used_axes_indices:
            original = ax_idx
            # Find first free index
            for k in range(len(axes_list)):
                if k not in used_axes_indices:
                    ax_idx = k
                    break
            print(f"RGB Cutouts: adjusted ax_idx from {original} to {ax_idx} for panel {panel_info.get('short_title')}")
        used_axes_indices.add(ax_idx)
        ax = axes_list[ax_idx]
        ax.set_facecolor(RGB_PANEL_BACKGROUND_COLOR)
        ax.tick_params(axis='both', which='both', bottom=False, top=False, left=False, right=False,
                       labelbottom=False, labelleft=False)
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_visible(False)

        channel_data = {}
        panel_all_found = True
        current_panel_wcs = None
        data_for_shape_check = None

        instrument = panel_info.get("instrument")

        exclude_patterns = RGB_FILTERS.get(instrument, {}).get("exclude_patterns", []) if instrument else []

        if panel_info.get("is_single_channel"):
            f_info = panel_info["filters"]["ha"]
            data, wcs_header = _find_and_extract_cutout_via_glob(
                BASE_FITS_PATH, f_info["id"], ra, dec, cutout_size_arcsec, f_info.get("canonical") or f_info["name"],
                galaxy_name=target_galaxy_name, preferred_path=current_fits or None,
                hdu_index=f_info.get("hdu"), muse_file=bool(f_info.get("muse"))
            )
            if data is not None:
                channel_data["ha"] = data
                data_for_shape_check = data
                current_panel_wcs = _rgb_cutout_wcs_from_header(wcs_header, f_info.get("canonical") or f_info["name"])
            else:
                panel_all_found = False
        else:
            channel_cutouts = {}
            for band in ["r", "g", "b"]:
                f_info = panel_info["filters"][band]
                band_exclude = [] if str(f_info.get("canonical") or "").upper() == "HA" else exclude_patterns
                data, temp_wcs_header = _find_and_extract_cutout_via_glob(
                    BASE_FITS_PATH, f_info["id"], ra, dec, cutout_size_arcsec, f_info.get("canonical") or f_info["name"],
                    exclude_patterns=band_exclude, galaxy_name=target_galaxy_name,
                    preferred_path=current_fits or None,
                    hdu_index=f_info.get("hdu"), muse_file=bool(f_info.get("muse"))
                )
                if data is not None:
                    channel_cutouts[band] = {
                        "data": data,
                        "wcs": _rgb_cutout_wcs_from_header(temp_wcs_header, f_info.get("canonical") or f_info["name"]),
                    }
                else:
                    panel_all_found = False
                    break
            if panel_all_found:
                aligned, ref_wcs = _regrid_rgb_channel_cutouts(channel_cutouts)
                if aligned is None:
                    panel_all_found = False
                    print(f"RGB Cutouts: Failed to regrid panel {panel_info['short_title']}")
                else:
                    channel_data.update(aligned)
                    data_for_shape_check = aligned.get("r")
                    current_panel_wcs = ref_wcs

        panel_wcs_objects[ax_idx] = current_panel_wcs
        all_data_found_flags[panel_info["full_title"]] = panel_all_found

        if not hide_titles:
            ax.text(RGB_TITLE_X_POSITION, RGB_TITLE_Y_POSITION, panel_info["short_title"],
                    transform=ax.transAxes, fontsize=title_font_size_value, color=RGB_TITLE_COLOR,
                    fontweight=RGB_TITLE_FONT_WEIGHT, ha='right', va='top',
                    bbox=dict(facecolor=RGB_TITLE_BBOX_FACECOLOR, alpha=RGB_TITLE_BBOX_ALPHA, edgecolor='none'))

        if not panel_all_found:
            plot_data_na(ax, title="")
            print(f"RGB Cutouts: Not all data found for panel {panel_info['short_title']}")
            continue

        if panel_info.get("is_single_channel"):
            ha_data = channel_data.get("ha")
            if _array_has_finite_pixels(ha_data):
                try:
                    norm = simple_norm(ha_data, stretch=RGB_HA_STRETCH, percent=RGB_HA_PERCENTILE)
                    ax.imshow(ha_data, origin='lower', cmap=RGB_HA_COLORMAP, norm=norm, aspect=RGB_IMSHOW_ASPECT)
                except Exception as exc:
                    print(f"RGB Cutouts: H-alpha display failed: {exc}")
                    plot_data_na(ax, title="")
            else:
                print("RGB Cutouts: H-alpha cutout has no finite pixels")
                plot_data_na(ax, title="")
        else:
            r_data, g_data, b_data = channel_data.get("r"), channel_data.get("g"), channel_data.get("b")
            if r_data is not None and g_data is not None and b_data is not None:
                try:
                    if panel_info.get("panel_id") == "hst":
                        rgb_image = create_display_rgb(r_data, g_data, b_data, panel_type="hst", source_index=0)
                    elif panel_info.get("panel_id") == "nircam":
                        rgb_image = create_display_rgb(r_data, g_data, b_data, panel_type="nircam")
                    elif panel_info.get("panel_id") == "miri":
                        rgb_image = create_display_rgb(r_data, g_data, b_data, panel_type="miri")
                    else:
                        rgb_image = create_display_rgb(r_data, g_data, b_data, q_min=RGB_DEFAULT_Q_MIN, q_max=RGB_DEFAULT_Q_MAX)
                except Exception as exc:
                    print(f"RGB Cutouts: RGB display failed for {panel_info['short_title']}: {exc}")
                    rgb_image = None
                if rgb_image is not None:
                    ax.imshow(rgb_image, origin='lower', aspect=RGB_IMSHOW_ASPECT)
                else:
                    print(f"Warning: RGB image creation failed for {panel_info['short_title']}")
                    plot_data_na(ax, title="")
            else:
                print(f"Warning: Missing channel data for {panel_info['short_title']} RGB panel")
                plot_data_na(ax, title="")

        retrieved_wcs = panel_wcs_objects[ax_idx]
        if retrieved_wcs and data_for_shape_check is not None:
            try:
                pixel_coords = retrieved_wcs.world_to_pixel_values(ra, dec)
                if 0 <= pixel_coords[0] < data_for_shape_check.shape[1] and 0 <= pixel_coords[1] < data_for_shape_check.shape[0]:
                    mface = RGB_MARKER_FACE_COLOR if isinstance(RGB_MARKER_FACE_COLOR, str) else 'none'
                    if mface.strip().lower() == 'none':
                        mface = 'none'
                    # Convert desired marker radius from arcsec to pixels using WCS scale
                    try:
                        from astropy.wcs.utils import proj_plane_pixel_scales
                        pixel_scales_deg = proj_plane_pixel_scales(retrieved_wcs)  # degrees/pixel for (y,x)
                        # Use mean of axes to get approx isotropic scale, convert deg->arcsec
                        arcsec_per_pixel = float(((pixel_scales_deg[0] + pixel_scales_deg[1]) / 2.0) * 3600.0)
                        radius_pixels = max(1.0, float(marker_size_arcsec) / max(arcsec_per_pixel, 1e-9))
                    except Exception:
                        # Fallback to a small visible radius if WCS scale not available
                        radius_pixels = 5.0

                    import matplotlib.patches as mpatches
                    cx, cy = pixel_coords[0], pixel_coords[1]
                    facecolor = mface if mface != 'none' else 'none'
                    edgecolor = marker_edge_color_value
                    lw = RGB_MARKER_EDGE_WIDTH
                    sym = (RGB_MARKER_SYMBOL or 'o')

                    def add_patch(p):
                        p.set_alpha(RGB_MARKER_ALPHA)
                        ax.add_patch(p)

                    if sym == 'o':
                        add_patch(mpatches.Circle((cx, cy), radius_pixels, facecolor=facecolor, edgecolor=edgecolor, linewidth=lw))
                    elif sym == 's':
                        side = radius_pixels * 2
                        add_patch(mpatches.Rectangle((cx - radius_pixels, cy - radius_pixels), side, side, facecolor=facecolor, edgecolor=edgecolor, linewidth=lw))
                    elif sym == 'D':
                        add_patch(mpatches.RegularPolygon((cx, cy), numVertices=4, radius=radius_pixels, orientation=0.78539816339, facecolor=facecolor, edgecolor=edgecolor, linewidth=lw))
                    elif sym == '^':
                        add_patch(mpatches.RegularPolygon((cx, cy + radius_pixels/3), numVertices=3, radius=radius_pixels, orientation=0, facecolor=facecolor, edgecolor=edgecolor, linewidth=lw))
                    elif sym == 'v':
                        add_patch(mpatches.RegularPolygon((cx, cy - radius_pixels/3), numVertices=3, radius=radius_pixels, orientation=3.1415926535, facecolor=facecolor, edgecolor=edgecolor, linewidth=lw))
                    elif sym == 'p':
                        add_patch(mpatches.RegularPolygon((cx, cy), numVertices=5, radius=radius_pixels, orientation=-3.1415926535/2, facecolor=facecolor, edgecolor=edgecolor, linewidth=lw))
                    elif sym == '+':
                        ax.plot([cx - radius_pixels, cx + radius_pixels], [cy, cy], color=edgecolor, linewidth=lw, alpha=RGB_MARKER_ALPHA)
                        ax.plot([cx, cx], [cy - radius_pixels, cy + radius_pixels], color=edgecolor, linewidth=lw, alpha=RGB_MARKER_ALPHA)
                    elif sym == 'x':
                        ax.plot([cx - radius_pixels, cx + radius_pixels], [cy - radius_pixels, cy + radius_pixels], color=edgecolor, linewidth=lw, alpha=RGB_MARKER_ALPHA)
                        ax.plot([cx + radius_pixels, cx - radius_pixels], [cy - radius_pixels, cy + radius_pixels], color=edgecolor, linewidth=lw, alpha=RGB_MARKER_ALPHA)
                    elif sym == '*':
                        ax.plot([cx - radius_pixels, cx + radius_pixels], [cy, cy], color=edgecolor, linewidth=lw, alpha=RGB_MARKER_ALPHA)
                        ax.plot([cx, cx], [cy - radius_pixels, cy + radius_pixels], color=edgecolor, linewidth=lw, alpha=RGB_MARKER_ALPHA)
                        ax.plot([cx - radius_pixels, cx + radius_pixels], [cy - radius_pixels, cy + radius_pixels], color=edgecolor, linewidth=lw, alpha=RGB_MARKER_ALPHA)
                        ax.plot([cx + radius_pixels, cx - radius_pixels], [cy - radius_pixels, cy + radius_pixels], color=edgecolor, linewidth=lw, alpha=RGB_MARKER_ALPHA)
                    elif sym == '.':
                        add_patch(mpatches.Circle((cx, cy), max(1.0, radius_pixels*0.35), facecolor=edgecolor if facecolor=='none' else facecolor, edgecolor=edgecolor, linewidth=lw))
                    else:
                        add_patch(mpatches.Circle((cx, cy), radius_pixels, facecolor=facecolor, edgecolor=edgecolor, linewidth=lw))
                else:
                    print(f"RA/Dec marker for {panel_info['short_title']} is outside image bounds based on WCS.")
            except Exception as e:
                print(f"Error plotting RA/Dec marker for {panel_info['short_title']}: {e}")

    fig.patch.set_facecolor(RGB_PANEL_BACKGROUND_COLOR)
    fig.subplots_adjust(left=0.0, right=1.0, bottom=0.0, top=1.0, wspace=0.0, hspace=0.0)

    image_dir = Path(IMAGE_DIR)
    image_dir.mkdir(exist_ok=True)
    safe_galaxy_name = "".join(c if c in RGB_ALLOWED_FILENAME_CHARS else RGB_FILENAME_REPLACEMENT_CHAR 
                              for c in target_galaxy_name).rstrip().replace(' ', RGB_FILENAME_REPLACEMENT_CHAR)
    if not safe_galaxy_name or safe_galaxy_name.lower() == "unknown":
        safe_galaxy_name = RGB_DEFAULT_GALAXY_NAME
    
    timestamp = int(time.time())
    filename = RGB_FILENAME_TEMPLATE.format(prefix=RGB_FILENAME_PREFIX, galaxy=safe_galaxy_name, ra=ra, dec=dec, timestamp=timestamp)
    filepath = image_dir / filename

    try:
        fig.savefig(str(filepath), dpi=RGB_OUTPUT_DPI, facecolor=fig.get_facecolor(), pad_inches=0)
        plt.close(fig)
        print(f"RGB Cutout panel saved to {filepath}")
        url_path = f"/{IMAGE_DIR}/{filename}"
        return JSONResponse(content={"message": "RGB cutouts generated successfully", "url": url_path,
                                   "filename": filename, "data_found_summary": all_data_found_flags,
                                   "galaxy_name": target_galaxy_name,
                                   "available_filters": available_filters,
                                   "selected_filters": selected_filters,
                                   "selected_hdus": selected_hdus,
                                   "filter_labels": filter_labels,
                                   "panel_order": panel_order_ids,
                                   "panel_titles": panel_titles,
                                   "style": {
                                       "cutout_size": cutout_size_arcsec,
                                       "marker_size": marker_size_arcsec,
                                       "marker_edge_color": marker_edge_color_value,
                                       "title_font_size": title_font_size_value,
                                   }})
    except Exception as e:
        plt.close(fig)
        print(f"Error saving RGB cutouts plot: {e}")
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": f"Failed to save RGB cutouts plot: {str(e)}"})

@app.get("/generate-all-rgb-cutouts/")
async def generate_all_rgb_cutouts(request: Request, catalog_name: str, count: int = Query(10), rows_per_page: int = Query(5)):
    """
    Generates RGB cutout panels for the first N sources in a catalog and stacks them vertically.
    Use count=-1 to include every source in the catalog.
    """
    if count == 0 or count < -1:
        return JSONResponse(status_code=400, content={"error": "count must be a positive integer, or -1 for all sources"})
    if rows_per_page < 1:
        return JSONResponse(status_code=400, content={"error": "rows_per_page must be at least 1"})

    base_dir = Path(".").resolve()
    catalog_table = loaded_catalogs.get(catalog_name)
    if catalog_table is None:
        catalog_dirs_to_try = []
        try:
            name = str(catalog_name).strip()
            candidates = [
                (base_dir, base_dir / name),
                (base_dir / CATALOGS_DIRECTORY, base_dir / CATALOGS_DIRECTORY / name),
                (base_dir / UPLOADS_DIRECTORY, base_dir / UPLOADS_DIRECTORY / name),
                (base_dir / FILES_DIRECTORY, base_dir / FILES_DIRECTORY / name),
            ]
            for candidate_dir, candidate_path in candidates:
                try:
                    if candidate_path.is_file():
                        catalog_dirs_to_try.append(candidate_dir)
                except Exception:
                    continue
        except Exception:
            pass
        catalog_dirs_to_try.append(Path(CATALOGS_DIRECTORY))

        for catalog_dir in catalog_dirs_to_try:
            try:
                catalog_table = get_astropy_table_from_catalog(catalog_name, catalog_dir)
                if catalog_table is not None:
                    loaded_catalogs[catalog_name] = catalog_table
                    break
            except Exception:
                continue

    if catalog_table is None:
        return JSONResponse(status_code=404, content={"error": f"Could not load catalog '{catalog_name}'."})

    available_cols_lower = {str(col).lower(): col for col in catalog_table.colnames}
    ra_col = None
    dec_col = None
    for potential_ra_name in RGB_RA_COLUMN_NAMES:
        if str(potential_ra_name).lower() in available_cols_lower:
            ra_col = available_cols_lower[str(potential_ra_name).lower()]
            break
    for potential_dec_name in RGB_DEC_COLUMN_NAMES:
        if str(potential_dec_name).lower() in available_cols_lower:
            dec_col = available_cols_lower[str(potential_dec_name).lower()]
            break
    if not ra_col or not dec_col:
        try:
            ra_col, dec_col = detect_coordinate_columns(catalog_table.colnames)
        except Exception:
            ra_col, dec_col = None, None

    if not ra_col or not dec_col:
        return JSONResponse(status_code=400, content={"error": f"Could not find RA/Dec columns in catalog '{catalog_name}'."})

    total_rows = len(catalog_table)
    requested_count = total_rows if count == -1 else min(count, total_rows)
    if requested_count <= 0:
        return JSONResponse(status_code=400, content={"error": "Catalog has no sources to process."})

    def _row_galaxy_name(row):
        for gal_col_name in RGB_GALAXY_COLUMN_NAMES:
            resolved_col = available_cols_lower.get(str(gal_col_name).lower())
            if not resolved_col:
                continue
            try:
                val = row[resolved_col]
                if isinstance(val, bytes):
                    val = val.decode("utf-8", errors="ignore")
                galaxy = str(val).strip()
                if galaxy and galaxy.lower() not in RGB_INVALID_GALAXY_NAMES:
                    return galaxy
            except Exception:
                continue
        return "UnknownGalaxy"

    generated_image_paths = []
    generated_image_sizes = []
    failures = []
    data_found_summary = {}

    for idx in range(requested_count):
        row = catalog_table[idx]
        try:
            ra_val = float(row[ra_col])
            dec_val = float(row[dec_col])
            if not (np.isfinite(ra_val) and np.isfinite(dec_val)):
                failures.append({"index": idx, "error": "Non-finite RA/Dec"})
                continue
        except Exception as coord_error:
            failures.append({"index": idx, "error": f"Invalid RA/Dec: {coord_error}"})
            continue

        try:
            def _generate_single_rgb():
                return asyncio.run(generate_rgb_cutouts(
                    request,
                    ra=ra_val,
                    dec=dec_val,
                    catalog_name=catalog_name,
                    galaxy_name=_row_galaxy_name(row)
                ))

            single_response = await asyncio.to_thread(_generate_single_rgb)
            if getattr(single_response, "status_code", 500) != 200:
                failures.append({"index": idx, "error": f"RGB generation failed with HTTP {single_response.status_code}"})
                continue

            payload = json.loads(single_response.body.decode("utf-8"))
            filename = payload.get("filename")
            if not filename:
                failures.append({"index": idx, "error": "RGB generation returned no filename"})
                continue

            image_path = Path(IMAGE_DIR) / filename
            if not image_path.is_file():
                failures.append({"index": idx, "error": f"Generated image not found: {filename}"})
                continue

            with Image.open(image_path) as img:
                generated_image_paths.append(image_path)
                generated_image_sizes.append(img.size)
            data_found_summary[f"Source {idx + 1}"] = payload.get("data_found_summary", {})
        except Exception as rgb_error:
            print(f"All RGB Cutouts: failed source {idx}: {rgb_error}")
            traceback.print_exc()
            failures.append({"index": idx, "error": str(rgb_error)})

    if not generated_image_paths:
        return JSONResponse(status_code=500, content={"error": "No RGB panels could be generated.", "failures": failures})

    image_dir = Path(IMAGE_DIR)
    image_dir.mkdir(exist_ok=True)
    safe_catalog_name = Path(str(catalog_name)).stem
    safe_catalog_name = "".join(c if c in RGB_ALLOWED_FILENAME_CHARS else RGB_FILENAME_REPLACEMENT_CHAR for c in safe_catalog_name).strip(RGB_FILENAME_REPLACEMENT_CHAR)
    if not safe_catalog_name:
        safe_catalog_name = "catalog"
    timestamp = int(time.time())
    filename = f"all_rgb_{safe_catalog_name}_{len(generated_image_paths)}sources_{timestamp}.pdf"
    filepath = image_dir / filename

    try:
        pdf_pages = []
        for page_start in range(0, len(generated_image_paths), rows_per_page):
            page_paths = generated_image_paths[page_start:page_start + rows_per_page]
            page_sizes = generated_image_sizes[page_start:page_start + rows_per_page]
            page_width = max(size[0] for size in page_sizes)
            page_height = sum(size[1] for size in page_sizes)
            page = Image.new("RGB", (page_width, page_height), color=(255, 255, 255))
            y_offset = 0
            for image_path, (img_width, img_height) in zip(page_paths, page_sizes):
                with Image.open(image_path) as img:
                    rgb_img = img.convert("RGB")
                    x_offset = (page_width - img_width) // 2
                    page.paste(rgb_img, (x_offset, y_offset))
                y_offset += img_height
            pdf_pages.append(page)

        first_page, rest_pages = pdf_pages[0], pdf_pages[1:]
        first_page.save(
            str(filepath),
            format="PDF",
            resolution=RGB_OUTPUT_DPI,
            save_all=True,
            append_images=rest_pages
        )
    except Exception as save_error:
        print(f"Error saving stacked RGB cutouts PDF: {save_error}")
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": f"Failed to save stacked RGB cutouts PDF: {str(save_error)}"})

    return JSONResponse(content={
        "message": "Stacked RGB cutouts generated successfully",
        "url": f"/{IMAGE_DIR}/{filename}",
        "filename": filename,
        "requested_count": requested_count,
        "generated_count": len(generated_image_paths),
        "rows_per_page": rows_per_page,
        "pdf_pages": math.ceil(len(generated_image_paths) / rows_per_page),
        "failures": failures,
        "data_found_summary": data_found_summary,
    })

# Add this to your main.py file
import subprocess
import sys
import os
import json
from fastapi import Form
from fastapi.responses import JSONResponse

# Helper function to run the peak finder script in a blocking manner
def _run_peak_finder_blocking(
    full_file_path: str,
    pix_across_beam: float,
    min_beams: float,
    beams_to_search: float,
    delta_rms: float,
    minval_rms: float,
    edge_clip: int
):
    peak_finder_script = os.path.join(os.path.dirname(__file__), 'peak_finder.py')
    cmd = [
        sys.executable,
        peak_finder_script,
        full_file_path,
        str(pix_across_beam),
        str(min_beams),
        str(beams_to_search),
        str(delta_rms),
        str(minval_rms),
        str(edge_clip)
    ]
    print(f"Executing peak finder command: {' '.join(cmd)}")
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False, # Don't raise exception on non-zero exit status
            timeout=PEAK_FINDER_TIMEOUT,  # 5-minute timeout, adjust as needed
            cwd=os.path.dirname(os.path.abspath(__file__))
        )
    except subprocess.TimeoutExpired:
        print("Peak finder script timed out")
        return {
            "error": "Peak finder script timed out after 5 minutes",
            "ra": [], "dec": [], "source_count": 0, "status_code": 500
        }

    print(f"Peak Finder STDOUT: {result.stdout}")
    print(f"Peak Finder STDERR: {result.stderr}")
    print(f"Peak Finder return code: {result.returncode}")

    if result.returncode != 0:
        return {
            "error": f"Peak finder script failed: {result.stderr or result.stdout}",
            "ra": [], "dec": [], "source_count": 0, "status_code": 500
        }
    
    try:
        json_match = re.search(r'({.*"source_count":\s*\d+})', result.stdout, re.DOTALL)
        if json_match:
            json_str = json_match.group(1)
            output_data = json.loads(json_str)
            if not isinstance(output_data, dict) or \
               not all(k in output_data for k in ["ra", "dec", "source_count"]):
                raise ValueError("Invalid JSON structure from peak_finder.py")
            output_data["status_code"] = 200
            return output_data
        else:
            raise ValueError("No valid JSON data found in peak finder output.")
    except (json.JSONDecodeError, ValueError) as e:
        print(f"Error parsing peak_finder.py output: {e}")
        return {
            "error": f"Error parsing output from peak finder: {str(e)}", 
            "raw_output": result.stdout[:1000],
            "ra": [], "dec": [], "source_count": 0, "status_code": 500
        }



class ConnectionManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)

    async def broadcast(self, message: str):
        for connection in self.active_connections:
            await connection.send_text(message)
manager = ConnectionManager()


import psutil
import json

def get_system_stats_data(app_process_names=['python']):
        # CPU
    cpu_percent = psutil.cpu_percent(interval=None)  # Non-blocking

    # RAM
    ram = psutil.virtual_memory()
    ram_total_gb = ram.total / (1024**3)
    ram_available_gb = ram.available / (1024**3)
    ram_used_gb = ram_total_gb - ram_available_gb
    ram_percent_used = ram.percent

    # Disk Usage for root directory '/'
    disk = psutil.disk_usage('/')
    disk_total_gb = disk.total / (1024**3)
    disk_used_gb = disk.used / (1024**3)
    disk_free_gb = disk.free / (1024**3)
    disk_percent_used = disk.percent

    # Top processes filtered by relevance to the app
    processes = []
    # This part for process filtering remains the same
    for proc in psutil.process_iter(['pid', 'name', 'cpu_percent']):
        try:
            proc_name = proc.info.get('name') or ''
            proc_name_lower = proc_name.lower()
            if app_process_names and any(name in proc_name_lower for name in app_process_names):
                if proc.info['cpu_percent'] is not None and proc.info['cpu_percent'] > 0.1:
                    processes.append({
                        'pid': proc.info['pid'],
                        'name': proc_name,
                        'cpu': proc.info['cpu_percent']
                    })
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    
    top_processes = sorted(processes, key=lambda p: p['cpu'], reverse=True)[:5]

    return {
        'cpu_percent': cpu_percent,
        'ram': {
            'total_gb': ram_total_gb,
            'available_gb': ram_available_gb,
            'used_gb': ram_used_gb,
            'percent_used': ram_percent_used,
        },
        'disk': {
            'total_gb': disk_total_gb,
            'used_gb': disk_used_gb,
            'free_gb': disk_free_gb,
            'percent_used': disk_percent_used,
        },
        'top_processes': top_processes
    }
async def system_stats_sender(manager: ConnectionManager):
    """Periodically fetches and sends system stats to all connected clients."""
    while True:
        stats_data = await get_system_stats_data()
        if stats_data:
            await manager.broadcast(json.dumps(stats_data))
        await asyncio.sleep(SYSTEM_STATS_UPDATE_INTERVAL)  # Updated from 2
@app.on_event("startup")
async def startup_event():
    # Initialize shared executor and tile render semaphore
    try:
        # Scale CPU usage aggressively by default on Ceph-like servers
        cpu_count = os.cpu_count() or 4
        max_workers_env = os.getenv("TILE_EXECUTOR_WORKERS")
        if max_workers_env is not None and max_workers_env.strip() != "":
            max_workers = int(max_workers_env)
        else:
            # Favor high thread count since numpy/PIL often release the GIL
            max_workers = max(8, min(64, cpu_count * 5))
    except Exception:
        max_workers = 4
    try:
        render_limit_env = os.getenv("TILE_RENDER_CONCURRENCY")
        if render_limit_env is not None and render_limit_env.strip() != "":
            render_limit = int(render_limit_env)
        else:
            render_limit = max(4, min(32, cpu_count * 2))
    except Exception:
        render_limit = 3
    try:
        fits_limit_env = os.getenv("FITS_INIT_CONCURRENCY")
        if fits_limit_env is not None and fits_limit_env.strip() != "":
            fits_limit = int(fits_limit_env)
        else:
            # Allow multiple concurrent header/data initializations
            fits_limit = max(2, min(16, cpu_count))
    except Exception:
        fits_limit = 2
    try:
        # Encourage multi-threaded math libs (only if not already set by operator)
        for _thr_var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
            if os.getenv(_thr_var) in (None, ""):
                os.environ[_thr_var] = str(cpu_count)
        if not hasattr(app.state, "thread_executor") or app.state.thread_executor is None:
            app.state.thread_executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="tiles")
        if not hasattr(app.state, "tile_render_semaphore") or app.state.tile_render_semaphore is None:
            app.state.tile_render_semaphore = asyncio.Semaphore(render_limit)
        if not hasattr(app.state, "fits_init_semaphore") or app.state.fits_init_semaphore is None:
            app.state.fits_init_semaphore = asyncio.Semaphore(fits_limit)
        _neloura_print(f"[startup] CPU={cpu_count}, executor(max_workers={max_workers}), tile(limit={render_limit}), fits(limit={fits_limit})")
        _neloura_print(f"[startup] Math threads: OMP={os.getenv('OMP_NUM_THREADS')}, OPENBLAS={os.getenv('OPENBLAS_NUM_THREADS')}, MKL={os.getenv('MKL_NUM_THREADS')}, NUMEXPR={os.getenv('NUMEXPR_NUM_THREADS')}")
    except Exception as _e:
        _neloura_print(f"[startup] Failed to initialize executor/semaphore: {_e}")

    # Start the background task
    asyncio.create_task(system_stats_sender(manager))
    # Start uploads auto-clean worker
    try:
        asyncio.create_task(uploads_auto_clean_worker())
        _neloura_print("[startup] uploads_auto_clean_worker scheduled")
    except Exception as _e:
        _neloura_print(f"[startup] Failed to schedule uploads_auto_clean_worker: {_e}")
    # Seed settings_profiles.json at startup so UI click isn't required
    try:
        from settings_api import _load_store as _sp_load, _save_store as _sp_save, _get_original_defaults as _sp_defaults
        store = _sp_load() or {}
        profiles = store.setdefault("profiles", [])
        if not any(p.get("name") == "default" for p in profiles):
            profiles.append({"name": "default", "settings": _sp_defaults(), "owner_session": None})
        # Preserve last active or set default
        store.setdefault("last_active_profile", "default")
        # Ensure mapping structure exists
        store.setdefault("active_by_session", {})
        _sp_save(store)
        _neloura_print("[startup] Ensured settings_profiles.json exists with default profile")
    except Exception as _e:
        _neloura_print(f"[startup] Failed to seed settings profiles: {_e}")

@app.on_event("shutdown")
async def shutdown_event():
    try:
        exec_obj = getattr(app.state, "thread_executor", None)
        if exec_obj is not None:
            exec_obj.shutdown(wait=False, cancel_futures=True)
            print("[shutdown] Thread executor shut down")
    except Exception as _e:
        print(f"[shutdown] Failed to shut down executor: {_e}")
@app.websocket("/ws/system-stats")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        # Send initial data immediately on connection
        # Offload initial stats fetch to a worker thread (shared executor)
        loop = asyncio.get_running_loop()
        initial_data = await loop.run_in_executor(app.state.thread_executor, get_system_stats_data)
        if initial_data:
            await websocket.send_text(json.dumps(initial_data))
            
        while True:
            # Keep the connection alive
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
        print("Client disconnected from system stats WebSocket.")




async def system_stats_sender(manager: ConnectionManager):
    """Periodically fetches and sends system stats to all connected clients."""
    while True:
        loop = asyncio.get_running_loop()
        stats_data = await loop.run_in_executor(None, get_system_stats_data)
        if stats_data:
            await manager.broadcast(json.dumps(stats_data))
        await asyncio.sleep(SYSTEM_STATS_UPDATE_INTERVAL) # Update interval
# --- Peak Finder Background Task Management ---
PEAK_FINDER_JOBS = {}
def peak_finder_worker(job_id: str, job_state: dict, params: dict):
    """
    This function runs in a separate process to perform peak finding.
    """
    try:
        print(f"[Worker {job_id}] Starting peak finding for {params['full_file_path']}", file=sys.stderr)
        
        job_state['status'] = 'running'
        job_state['progress'] = 0
        job_state['eta'] = -1  # Use -1 to indicate "calculating..."
        start_time = time.time()

        def progress_reporter(progress, stage=""):
            # This callback is passed to the long-running task
            job_state['progress'] = progress
            job_state['stage'] = stage
            
            # --- Correct ETA Calculation ---
            if progress > 5 and progress < 100:
                elapsed = time.time() - start_time
                eta = (elapsed / progress) * (100 - progress) if progress > 0 else -1
                job_state['eta'] = round(eta)
            else:
                job_state['eta'] = -1  # Use -1 when not actively calculating

        # Call the actual peak finder (updated signature and args)
        from peak_finder import find_sources
        ra, dec, x, y, x_bl_out, y_bl_out = find_sources(
            fits_file=params['full_file_path'],
            pix_across_beam=params['pix_across_beam'],
            min_beams=params['min_beams'],
            beams_to_search=params['beams_to_search'],
            delta_rms=params['delta_rms'],
            minval_rms=params['minval_rms'],
            edge_clip=params['edge_clip'],
            filter_name=params.get('filterName'),
            progress_reporter=progress_reporter,
            hdu_index=params.get('hdu_index', 0)
        )
        
        # --- Final Update ---
        job_state['progress'] = 100
        job_state['eta'] = 0
        job_state['stage'] = 'Complete'
        job_state['result'] = {
            "sources": {
                "ra": ra, "dec": dec,
                "x": x, "y": y,
                "x_bottom_left": x_bl_out, "y_bottom_left": y_bl_out,
                "source_count": len(ra)
            }
        }
        job_state['status'] = 'complete'
        print(f"[Worker {job_id}] Peak finding complete.", file=sys.stderr)

    except Exception as e:
        print(f"[Worker {job_id}] Error during peak finding: {e}", file=sys.stderr)
        print(traceback.format_exc(), file=sys.stderr)
        job_state['status'] = 'error'
        job_state['error'] = str(e)       



@app.post("/start-peak-finder/")
async def start_peak_finder(
    fits_file: str = Form(...),
    pix_across_beam: float = Form(PEAK_FINDER_DEFAULTS['pix_across_beam']),
    min_beams: float = Form(PEAK_FINDER_DEFAULTS['min_beams']),
    beams_to_search: float = Form(PEAK_FINDER_DEFAULTS['beams_to_search']),
    delta_rms: float = Form(PEAK_FINDER_DEFAULTS['delta_rms']),
    minval_rms: float = Form(PEAK_FINDER_DEFAULTS['minval_rms']),
    edge_clip: int = Form(PEAK_FINDER_DEFAULTS['edge_clip']),
    filterName: str = Form('Not JWST Filter'),
    hdu_index: int = Form(0),
):
    job_id = str(uuid.uuid4())
    
    manager = Manager()
    job_state = manager.dict({
        'status': 'queued',
        'progress': 0,
        'eta': -1,
        'stage': 'Initializing',
        'result': None,
        'error': None
    })
    
    # Resolve the file path relative to the server's working directory.
    # In the Qt app, CWD is set to ~/Neloura; when running from source it's the project root.
    candidate_path = Path(fits_file)
    if not candidate_path.is_absolute():
        candidate_path = Path.cwd() / fits_file
    full_file_path = candidate_path
    
    if not os.path.exists(full_file_path):
        raise HTTPException(status_code=404, detail=f"File not found at {full_file_path}")

    params = {
        'full_file_path': str(full_file_path),
        'pix_across_beam': pix_across_beam,
        'min_beams': min_beams,
        'beams_to_search': beams_to_search,
        'delta_rms': delta_rms,
        'minval_rms': minval_rms,
        'edge_clip': edge_clip,
        'filterName': filterName,  # pass through to find_sources for photometry
        'hdu_index': hdu_index,
    }

    process = Process(target=peak_finder_worker, args=(job_id, job_state, params))
    process.start()
    
    PEAK_FINDER_JOBS[job_id] = {'process': process, 'state': job_state}
    
    print(f"Started peak finder job: {job_id}", file=sys.stderr)
    return {"job_id": job_id}

@app.get("/peak-finder-status/{job_id}")
@app.get("/peak-finder-status/{job_id}/")
async def get_peak_finder_status(job_id: str):
    job = PEAK_FINDER_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
        
    job_state = dict(job['state'])
    
    if job_state['status'] in ['complete', 'error']:
        job['process'].join()
        # To save memory, we can remove the job after some time
        # For now, let's keep it for client retrieval
        # del PEAK_FINDER_JOBS[job_id]

    return JSONResponse(content=job_state)
# --- End Peak Finder Background Task Management ---


class ContourRequest(BaseModel):
    action: str
    source_path: str
    source_hdu: int | None = None
    source_slice: int | None = None
    target_path: str | None = None
    target_hdu: int | None = None
    target_slice: int | None = None
    number: int = 5
    scale: str = "linear"
    smooth: int = 1
    low: float | None = None
    high: float | None = None
    levels: list | None = None


def _contour_job(payload: ContourRequest):
    from contour_calc import run_apply, run_generate, run_limits

    source = str(_fits_file_for_header(payload.source_path))
    action = str(payload.action or "").strip().lower()
    if action == "limits":
        return run_limits(
            source,
            payload.source_hdu,
            payload.source_slice,
            payload.smooth,
        )
    if action == "generate":
        return run_generate(
            source,
            payload.source_hdu,
            payload.source_slice,
            payload.smooth,
            payload.number,
            payload.scale,
            payload.low,
            payload.high,
        )
    if action == "apply":
        if not payload.target_path:
            raise ValueError("Open an image before applying contours.")
        target = str(_fits_file_for_header(payload.target_path))
        return run_apply(
            source,
            payload.source_hdu,
            payload.source_slice,
            target,
            payload.target_hdu,
            payload.target_slice,
            payload.smooth,
            payload.levels or [],
        )
    raise ValueError("Unknown contour action.")


@app.post("/api/contours")
async def api_contours(payload: ContourRequest):
    """DS9-style contour levels, drawn in the open image's display pixels."""
    loop = asyncio.get_running_loop()
    executor = getattr(app.state, "thread_executor", None)
    try:
        result = await loop.run_in_executor(executor, _contour_job, payload)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("Contour request failed: %s", exc)
        raise HTTPException(status_code=500, detail="Contours could not be calculated.") from exc
    return JSONResponse(content=result)


if __name__ == "__main__":
    # Allow running the API with: python main.py
    # Mirrors: uvicorn main:app --host 127.0.0.1 --port 8000 --reload
    uvicorn.run("main:app", host=UVICORN_HOST, port=UVICORN_PORT, reload=UVICORN_RELOAD_MODE)
