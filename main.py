#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Wrapper script to run the main application from the src directory.

This script ensures proper Python path handling when running from the project root.
The working directory is left where the person ran it, so a relative --xml or
--output-dir means what they expect.
"""

import sys
import os

# Get project root directory (where this script is located)
project_root = os.path.dirname(os.path.abspath(__file__))
src_path = os.path.join(project_root, 'src')

# Add src directory to Python path so imports work
if src_path not in sys.path:
    sys.path.insert(0, src_path)

# Import and run main function from src/main.py
from main import main

if __name__ == "__main__":
    main()

