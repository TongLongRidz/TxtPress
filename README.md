# TxtPress

## Project Structure

```text
TxtPress/
├── dist/
│   └── TxtPress/
│       └── TxtPress.exe
├── run.py
├── TxtPress.spec
├── build_exe.ps1
├── requirements.txt
├── pyproject.toml
├── DECISIONS.md
├── native/
│   └── wasapi_capture/
│       ├── wasapi_capture.csproj
│       └── Program.cs
├── src/
│   └── txtpress/
│       ├── main.py
│       ├── config.py
│       ├── models.py
│       ├── audio/
│       │   ├── capture.py
│       │   ├── preprocessor.py
│       │   ├── vad_chunker.py
│       │   └── windows_enum.py
│       ├── transcription/
│       │   ├── engine.py
│       │   ├── live_pipeline.py
│       │   └── file_pipeline.py
│       ├── storage/
│       │   ├── database.py
│       │   └── exporter.py
│       └── ui/
│           ├── theme.py
│           ├── main_window.py
│           ├── live_view.py
│           ├── file_view.py
│           ├── history_view.py
│           ├── transcript_viewer.py
│           └── settings_view.py
└── tests/
    ├── test_audio_pipeline.py
    ├── test_storage_and_export.py
    └── test_file_and_transcription.py
```

## Tech Stack

- **Desktop UI**: Python 3.11, PySide6 (Qt 6)
- **Speech Recognition**: faster-whisper (CTranslate2 INT8/FP16), Silero VAD (ONNX Runtime)
- **Media Decoding**: PyAV (bundled FFmpeg C libraries)
- **Audio Capture (Windows)**: Native C# (.NET) WASAPI Process Loopback (`ActivateAudioInterfaceAsync` / `VAD\Process_Loopback`) and System Loopback helper, `sounddevice` for optional microphone input
- **Local Storage**: SQLite (WAL mode)
- **Packaging**: PyInstaller (`TxtPress.spec`, bytecode optimization level 2, stripped unused Qt modules)

## How to Run

### Run Prebuilt Executable (Windows)

```powershell
.\dist\TxtPress\TxtPress.exe
```

### Run from Source

1. Build the Windows WASAPI capture helper:

```powershell
dotnet build native\wasapi_capture\wasapi_capture.csproj -c Release -o native\wasapi_capture\bin\release_out
```

2. Create a virtual environment and install Python dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

3. Launch the application:

```powershell
.\.venv\Scripts\python.exe run.py
```

### Rebuild the `.exe`

```powershell
.\build_exe.ps1
```

### Run Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
