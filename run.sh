#!/bin/bash
set -e
cd "$(dirname "$0")"
exec caffeinate -d -i ./venv/bin/python app.py
