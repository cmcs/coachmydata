#!/bin/bash
# Development runner

cd "$(dirname "$0")"

# Load .env from project root
if [ -f ../.env ]; then
    export $(cat ../.env | grep -v '^#' | xargs)
fi

# Activate venv if exists
if [ -d "venv" ]; then
    source venv/bin/activate
fi

# Run Flask in debug mode
python app.py
