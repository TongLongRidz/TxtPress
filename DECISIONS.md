# Architectural and Engineering Decisions

## 1. Core Technology Stack
- **Language & Runtime**: Python 3.11 + C# (.NET) native audio capture helper.
- **Desktop UI**: **PySide6 (Qt 6)**.
  - *Why*: Native desktop rendering, low idle RAM (~70–120 MB vs Electron's 300+ MB), fast startup, built-in `QMediaPlayer` for timestamped media playback, native drag-and-drop, and in-process integration with CTranslate2/PyAV without IPC serialization overhead.
- **Speech Recognition Engine**: **faster-whisper (CTranslate2)**.
  - *Why*: Up to 4x faster and significantly lower RAM than OpenAI Whisper via CTranslate2 INT8 quantization on CPU (and FP16/INT8_FLOAT16 on CUDA when available). Bundles Silero VAD via ONNX Runtime (`vad_filter=True`) for accurate speech segmentation without needing PyTorch. Strong multilingual support for Thai (`th`), English (`en`), and Thai-English code-switching (especially with `small`, `medium`, and `large-v3-turbo` models).
- **Media Decoding**: **PyAV (`av`)**.
  - *Why*: Bundles FFmpeg C libraries directly inside Python wheels—no external `ffmpeg.exe` required. Supports streaming chunk-by-chunk decoding and resampling of MP4, MKV, MOV, AVI, MP3, WAV, M4A, AAC, FLAC, and WebM without loading full files into RAM.
- **Live Audio Capture (Windows)**:
  - **Per-Application Capture**: Dedicated lightweight C#/.NET helper (`native/wasapi_capture`) calling Windows 10/11 `ActivateAudioInterfaceAsync` with `VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK` (`PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE`). Captures audio exclusively from the selected application window's process tree and streams raw PCM frames over stdout.
  - **System Loopback & Microphone**: WASAPI default output loopback (in the same helper) as a clearly labeled fallback when process loopback is unavailable or when user selects "All System Audio", plus optional microphone capture via `sounddevice` (PortAudio/WASAPI) as an independent source.
- **Local Storage**: **SQLite (`sqlite3`)** with WAL mode.
  - *Why*: Zero-configuration, ACID-compliant, crash-safe (prevents data loss on interrupted live sessions), lightweight, fast full-text/segment search.
- **Speaker Diarization**:
  - *Decision*: Acoustic-embedding diarization (e.g., pyannote) requires PyTorch + gated HuggingFace tokens + heavy RAM/GPU. Instead, we support **source-based speaker labeling** when both Meeting Audio (Remote) and Microphone (Local/You) are captured simultaneously, and keep speaker fields editable per segment without fabricating unverified speaker IDs.

## 2. Real-Time Transcription Pipeline
- Separate stages: `AudioCapture -> BoundedQueue -> Preprocessor (resample 16kHz mono float32 + peak/RMS metering) -> Energy/Silero VAD Chunker -> TranscriptionWorker (faster-whisper) -> PostProcessor & TimestampManager -> SQLite Persistence & Qt Signal Event Delivery`.
- **Chunking Strategy**: VAD-driven utterance segmentation with configurable max chunk duration (default 8–12s), min speech duration (0.4s), silence commit threshold (0.65s), and short overlap/pre-roll (0.25s) so words at boundaries are not clipped.
- **No Duplicate Re-transcription**: Once an utterance is finalized (on silence or max duration), it is committed once with accurate monotonic session timestamps and persisted to SQLite. Optional lightweight interim preview is clearly separated from committed segments and never duplicates committed text.
- **Bilingual & Code-Switching**:
  - Supports `auto` (per-chunk language detection so a meeting can switch freely between Thai and English), `th` (Thai), `en` (English), and `th-en` (bilingual mode: auto-detects per utterance with Thai/English prompt conditioning to preserve English technical terms inside Thai speech and prevent hallucination into unrelated languages).

## 3. Resource & Memory Management
- Models are loaded lazily on first transcription and unloaded on demand or when switching models.
- Single `TranscriptionEngine` instance shared across live and file transcription (never runs two models simultaneously).
- Bounded queues (`maxsize`) with drop-oldest / backpressure accounting to prevent unbounded RAM growth during long meetings.
- File transcription streams audio via PyAV in 30-second sliding windows directly to the recognizer—memory stays flat regardless of multi-hour video file size.
