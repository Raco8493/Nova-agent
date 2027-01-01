Write-Host "Setting up NEXORA Desktop..." -ForegroundColor Cyan
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Error "Python 3.10+ was not found. Install Python from python.org, then reopen PowerShell."
    exit 1
}
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Warning "Ollama was not found. Install Ollama for Windows, then run: ollama pull qwen2.5-coder:1.5b"
} else {
    Write-Host "Ollama detected. Make sure a model is available: ollama pull qwen2.5-coder:1.5b" -ForegroundColor Green
}
Write-Host "Setup complete. Start NEXORA with: python app.py" -ForegroundColor Green
