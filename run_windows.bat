@echo off
python -m venv .venv
call .venv\Scripts\activate
pip install -r requirements.txt
ollama pull qwen2.5:3b
ollama serve
