using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

namespace WasapiCapture;

internal static class Program
{
    private const string VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK = "VAD\\Process_Loopback";

    private const int AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK = 1;
    private const int PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE = 0;

    private const uint AUDCLNT_SHAREMODE_SHARED = 0;
    private const uint AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000;
    private const uint AUDCLNT_STREAMFLAGS_EVENTCALLBACK = 0x00040000;
    private const uint AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM = 0x80000000;
    private const uint AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY = 0x08000000;

    private const uint AUDCLNT_BUFFERFLAGS_SILENT = 0x2;
    private const int AUDCLNT_E_DEVICE_INVALIDATED = unchecked((int)0x88890004);
    private const int S_OK = 0;
    private const int AUDCLNT_S_BUFFER_EMPTY = 0x08890001;

    private const ushort WAVE_FORMAT_PCM = 1;
    private const ushort WAVE_FORMAT_IEEE_FLOAT = 3;
    private const ushort WAVE_FORMAT_EXTENSIBLE = 0xFFFE;

    private const int VT_BLOB = 65;

    private static readonly Guid IID_IAudioClient = new("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2");
    private static readonly Guid IID_IAudioCaptureClient = new("C8ADBD64-E71E-48a0-A4DE-185C395CD317");
    private static readonly Guid CLSID_MMDeviceEnumerator = new("BCDE0395-E52F-467C-8E3D-C4579291692E");

    private static volatile bool _running = true;

    static int Main(string[] args)
    {
        Console.CancelKeyPress += (_, e) =>
        {
            e.Cancel = true;
            _running = false;
        };

        string mode = "system";
        uint targetPid = 0;
        int sampleRate = 16000;
        ushort channels = 1;

        for (int i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--pid" when i + 1 < args.Length:
                    mode = "process";
                    if (!uint.TryParse(args[++i], out targetPid) || targetPid == 0)
                    {
                        EmitError("Invalid --pid value");
                        return 2;
                    }
                    break;
                case "--system":
                    mode = "system";
                    break;
                case "--rate" when i + 1 < args.Length:
                    if (int.TryParse(args[++i], out int r) && r >= 8000 && r <= 96000)
                        sampleRate = r;
                    break;
                case "--channels" when i + 1 < args.Length:
                    if (ushort.TryParse(args[++i], out ushort c) && (c == 1 || c == 2))
                        channels = c;
                    break;
            }
        }

        // Run capture on an MTA thread (required for ActivateAudioInterfaceAsync)
        int exitCode = 0;
        var thread = new Thread(() =>
        {
            try
            {
                exitCode = mode == "process"
                    ? RunProcessLoopback(targetPid, sampleRate, channels)
                    : RunSystemLoopback(sampleRate, channels);
            }
            catch (Exception ex)
            {
                EmitError($"Capture failed: {ex.Message} (0x{ex.HResult:X8})");
                exitCode = 1;
            }
        });
        thread.SetApartmentState(ApartmentState.MTA);
        thread.Start();
        thread.Join();
        return exitCode;
    }

    private static int RunProcessLoopback(uint pid, int sampleRate, ushort channels)
    {
        var loopbackParams = new AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS
        {
            TargetProcessId = pid,
            ProcessLoopbackMode = PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE
        };

        var activationParams = new AUDIOCLIENT_ACTIVATION_PARAMS
        {
            ActivationType = AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK,
            ProcessLoopbackParams = loopbackParams
        };

        int blobSize = Marshal.SizeOf<AUDIOCLIENT_ACTIVATION_PARAMS>();
        IntPtr blobPtr = Marshal.AllocHGlobal(blobSize);
        IntPtr propPtr = IntPtr.Zero;
        try
        {
            Marshal.StructureToPtr(activationParams, blobPtr, false);
            var propVariant = new PROPVARIANT_BLOB
            {
                vt = VT_BLOB,
                wReserved1 = 0,
                wReserved2 = 0,
                wReserved3 = 0,
                cbSize = (uint)blobSize,
                pBlobData = blobPtr
            };

            propPtr = Marshal.AllocHGlobal(Marshal.SizeOf<PROPVARIANT_BLOB>());
            Marshal.StructureToPtr(propVariant, propPtr, false);

            var handler = new ActivationCompletionHandler();
            Guid iid = IID_IAudioClient;
            int hr = ActivateAudioInterfaceAsync(
                VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK,
                ref iid,
                propPtr,
                handler,
                out IntPtr asyncOp);

            if (hr < 0)
            {
                EmitError($"ActivateAudioInterfaceAsync failed: 0x{hr:X8}");
                return 10;
            }

            if (!handler.Wait(5000))
            {
                EmitError("Timed out waiting for process loopback activation");
                return 11;
            }

            if (asyncOp != IntPtr.Zero)
                Marshal.Release(asyncOp);

            if (handler.ActivateResult < 0 || handler.AudioClient == null)
            {
                EmitError($"Process loopback activation error: 0x{handler.ActivateResult:X8}");
                return 12;
            }

            return CaptureLoop(handler.AudioClient, "process_loopback", pid, sampleRate, channels, useMixFormatFallback: false);
        }
        finally
        {
            if (propPtr != IntPtr.Zero) Marshal.FreeHGlobal(propPtr);
            Marshal.FreeHGlobal(blobPtr);
        }
    }

    private static int RunSystemLoopback(int sampleRate, ushort channels)
    {
        var enumeratorType = Type.GetTypeFromCLSID(CLSID_MMDeviceEnumerator)
            ?? throw new InvalidOperationException("Cannot resolve MMDeviceEnumerator CLSID");
        var enumerator = (IMMDeviceEnumerator)Activator.CreateInstance(enumeratorType)!;

        int hr = enumerator.GetDefaultAudioEndpoint(0 /* eRender */, 0 /* eConsole */, out IMMDevice device);
        if (hr < 0 || device == null)
        {
            EmitError($"No default audio output device available (0x{hr:X8})");
            return 20;
        }

        Guid iid = IID_IAudioClient;
        hr = device.Activate(ref iid, 23 /* CLSCTX_ALL */, IntPtr.Zero, out object clientObj);
        if (hr < 0 || clientObj == null)
        {
            EmitError($"Failed to activate default output IAudioClient (0x{hr:X8})");
            return 21;
        }

        var audioClient = (IAudioClient)clientObj;
        return CaptureLoop(audioClient, "system_loopback", 0, sampleRate, channels, useMixFormatFallback: true);
    }

    private static int CaptureLoop(
        IAudioClient audioClient,
        string modeName,
        uint pid,
        int desiredRate,
        ushort desiredChannels,
        bool useMixFormatFallback)
    {
        ushort bitsPerSample = 16;
        ushort blockAlign = (ushort)(desiredChannels * (bitsPerSample / 8));
        var wf = new WAVEFORMATEX
        {
            wFormatTag = WAVE_FORMAT_PCM,
            nChannels = desiredChannels,
            nSamplesPerSec = (uint)desiredRate,
            nAvgBytesPerSec = (uint)(desiredRate * blockAlign),
            nBlockAlign = blockAlign,
            wBitsPerSample = bitsPerSample,
            cbSize = 0
        };

        int actualRate = desiredRate;
        ushort actualChannels = desiredChannels;
        ushort actualBits = bitsPerSample;
        bool isFloat = false;

        long bufferDuration = 2_000_000; // 200ms in 100ns units
        uint flags = AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY;

        IntPtr wfPtr = Marshal.AllocHGlobal(Marshal.SizeOf<WAVEFORMATEX>());
        IntPtr mixFmtPtr = IntPtr.Zero;
        try
        {
            Marshal.StructureToPtr(wf, wfPtr, false);
            int hr = audioClient.Initialize(AUDCLNT_SHAREMODE_SHARED, flags, bufferDuration, 0, wfPtr, IntPtr.Zero);

            if (hr < 0)
            {
                // Fallback 1: Try 48kHz stereo 16-bit PCM without autoconvert (process loopback always supports standard PCM)
                wf.nChannels = 2;
                wf.nSamplesPerSec = 48000;
                wf.wBitsPerSample = 16;
                wf.nBlockAlign = 4;
                wf.nAvgBytesPerSec = 48000 * 4;
                Marshal.StructureToPtr(wf, wfPtr, false);

                hr = audioClient.Initialize(AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_LOOPBACK, bufferDuration, 0, wfPtr, IntPtr.Zero);
                if (hr >= 0)
                {
                    actualRate = 48000;
                    actualChannels = 2;
                    actualBits = 16;
                    isFloat = false;
                }
                else if (useMixFormatFallback)
                {
                    // Fallback 2: Use device mix format for system loopback
                    hr = audioClient.GetMixFormat(out mixFmtPtr);
                    if (hr < 0 || mixFmtPtr == IntPtr.Zero)
                    {
                        EmitError($"IAudioClient.Initialize & GetMixFormat failed (0x{hr:X8})");
                        return 30;
                    }
                    var mix = Marshal.PtrToStructure<WAVEFORMATEX>(mixFmtPtr);
                    hr = audioClient.Initialize(AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_LOOPBACK, bufferDuration, 0, mixFmtPtr, IntPtr.Zero);
                    if (hr < 0)
                    {
                        EmitError($"IAudioClient.Initialize(mixFormat) failed (0x{hr:X8})");
                        return 31;
                    }
                    actualRate = (int)mix.nSamplesPerSec;
                    actualChannels = mix.nChannels;
                    actualBits = mix.wBitsPerSample;
                    isFloat = mix.wFormatTag == WAVE_FORMAT_IEEE_FLOAT || (mix.wFormatTag == WAVE_FORMAT_EXTENSIBLE && mix.wBitsPerSample == 32);
                }
                else
                {
                    EmitError($"IAudioClient.Initialize failed (0x{hr:X8})");
                    return 32;
                }
            }

            Guid captureIid = IID_IAudioCaptureClient;
            hr = audioClient.GetService(ref captureIid, out object captureObj);
            if (hr < 0 || captureObj == null)
            {
                EmitError($"GetService(IAudioCaptureClient) failed (0x{hr:X8})");
                return 33;
            }
            var captureClient = (IAudioCaptureClient)captureObj;

            hr = audioClient.Start();
            if (hr < 0)
            {
                EmitError($"IAudioClient.Start failed (0x{hr:X8})");
                return 34;
            }

            // Emit ready header on stderr so parent knows exact PCM parameters
            string fmtStr = isFloat ? "f32le" : "s16le";
            Console.Error.WriteLine(
                $"{{\"status\":\"ready\",\"mode\":\"{modeName}\",\"pid\":{pid},\"sample_rate\":{actualRate},\"channels\":{actualChannels},\"bits\":{actualBits},\"format\":\"{fmtStr}\"}}");
            Console.Error.Flush();

            int bytesPerFrame = actualChannels * (actualBits / 8);
            using Stream stdout = Console.OpenStandardOutput();
            byte[] transferBuf = new byte[actualRate * bytesPerFrame / 2]; // 500ms scratch buffer

            while (_running)
            {
                hr = captureClient.GetNextPacketSize(out uint packetFrames);
                if (hr == AUDCLNT_E_DEVICE_INVALIDATED)
                {
                    EmitError("Audio device invalidated");
                    return 40;
                }
                if (hr < 0)
                {
                    EmitError($"GetNextPacketSize failed (0x{hr:X8})");
                    return 41;
                }

                if (packetFrames == 0)
                {
                    Thread.Sleep(10);
                    continue;
                }

                while (packetFrames > 0 && _running)
                {
                    hr = captureClient.GetBuffer(
                        out IntPtr dataPtr,
                        out uint numFrames,
                        out uint bufFlags,
                        out _,
                        out _);

                    if (hr == AUDCLNT_S_BUFFER_EMPTY)
                        break;
                    if (hr == AUDCLNT_E_DEVICE_INVALIDATED)
                    {
                        EmitError("Audio device invalidated");
                        return 40;
                    }
                    if (hr < 0)
                    {
                        EmitError($"GetBuffer failed (0x{hr:X8})");
                        return 42;
                    }

                    int byteCount = (int)(numFrames * bytesPerFrame);
                    if (byteCount > 0)
                    {
                        if (transferBuf.Length < byteCount)
                            transferBuf = new byte[byteCount];

                        if ((bufFlags & AUDCLNT_BUFFERFLAGS_SILENT) != 0 || dataPtr == IntPtr.Zero)
                        {
                            Array.Clear(transferBuf, 0, byteCount);
                        }
                        else
                        {
                            Marshal.Copy(dataPtr, transferBuf, 0, byteCount);
                        }

                        try
                        {
                            stdout.Write(transferBuf, 0, byteCount);
                            stdout.Flush();
                        }
                        catch (IOException)
                        {
                            // Parent closed stdout pipe -> clean shutdown
                            _running = false;
                        }
                    }

                    captureClient.ReleaseBuffer(numFrames);

                    hr = captureClient.GetNextPacketSize(out packetFrames);
                    if (hr < 0)
                        break;
                }
            }

            audioClient.Stop();
            return 0;
        }
        finally
        {
            if (mixFmtPtr != IntPtr.Zero) Marshal.FreeCoTaskMem(mixFmtPtr);
            Marshal.FreeHGlobal(wfPtr);
        }
    }

    private static void EmitError(string message)
    {
        string escaped = message.Replace("\\", "\\\\").Replace("\"", "\\\"");
        Console.Error.WriteLine($"{{\"status\":\"error\",\"message\":\"{escaped}\"}}");
        Console.Error.Flush();
    }

    [DllImport("mmdevapi.dll", ExactSpelling = true, PreserveSig = true)]
    private static extern int ActivateAudioInterfaceAsync(
        [MarshalAs(UnmanagedType.LPWStr)] string deviceInterfacePath,
        ref Guid riid,
        IntPtr activationParams,
        IActivateAudioInterfaceCompletionHandler completionHandler,
        out IntPtr activationOperation);

    [StructLayout(LayoutKind.Sequential)]
    private struct AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS
    {
        public uint TargetProcessId;
        public int ProcessLoopbackMode;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct AUDIOCLIENT_ACTIVATION_PARAMS
    {
        public int ActivationType;
        public AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS ProcessLoopbackParams;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct PROPVARIANT_BLOB
    {
        public ushort vt;
        public ushort wReserved1;
        public ushort wReserved2;
        public ushort wReserved3;
        public uint cbSize;
        public IntPtr pBlobData;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct WAVEFORMATEX
    {
        public ushort wFormatTag;
        public ushort nChannels;
        public uint nSamplesPerSec;
        public uint nAvgBytesPerSec;
        public ushort nBlockAlign;
        public ushort wBitsPerSample;
        public ushort cbSize;
    }

    [ComImport, Guid("41D949AB-9862-444A-80F6-C261334DA5EB"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IActivateAudioInterfaceCompletionHandler
    {
        [PreserveSig]
        int ActivateCompleted(IActivateAudioInterfaceAsyncOperation activateOperation);
    }

    [ComImport, Guid("72A22D78-CDE4-431D-B8CC-843A71199B6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IActivateAudioInterfaceAsyncOperation
    {
        [PreserveSig]
        int GetActivateResult(
            out int activateResult,
            [MarshalAs(UnmanagedType.IUnknown)] out object? activatedInterface);
    }

    [ComImport, Guid("94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IAgileObject { }

    private sealed class ActivationCompletionHandler : IActivateAudioInterfaceCompletionHandler, IAgileObject
    {
        private readonly ManualResetEventSlim _done = new(false);
        public int ActivateResult { get; private set; } = -1;
        public IAudioClient? AudioClient { get; private set; }

        public int ActivateCompleted(IActivateAudioInterfaceAsyncOperation activateOperation)
        {
            int hr = activateOperation.GetActivateResult(out int activateHr, out object? obj);
            ActivateResult = hr < 0 ? hr : activateHr;
            if (ActivateResult >= 0 && obj != null)
            {
                AudioClient = (IAudioClient)obj;
            }
            _done.Set();
            return S_OK;
        }

        public bool Wait(int timeoutMs) => _done.Wait(timeoutMs);
    }

    [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IMMDeviceEnumerator
    {
        [PreserveSig] int EnumAudioEndpoints(int dataFlow, uint dwStateMask, out IntPtr ppDevices);
        [PreserveSig] int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppEndpoint);
    }

    [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IMMDevice
    {
        [PreserveSig]
        int Activate(ref Guid iid, uint dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface);
    }

    [ComImport, Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IAudioClient
    {
        [PreserveSig] int Initialize(uint shareMode, uint streamFlags, long hnsBufferDuration, long hnsPeriodicity, IntPtr pFormat, IntPtr audioSessionGuid);
        [PreserveSig] int GetBufferSize(out uint pNumBufferFrames);
        [PreserveSig] int GetStreamLatency(out long phnsLatency);
        [PreserveSig] int GetCurrentPadding(out uint pNumPaddingFrames);
        [PreserveSig] int IsFormatSupported(uint shareMode, IntPtr pFormat, out IntPtr ppClosestMatch);
        [PreserveSig] int GetMixFormat(out IntPtr ppDeviceFormat);
        [PreserveSig] int GetDevicePeriod(out long phnsDefaultDevicePeriod, out long phnsMinimumDevicePeriod);
        [PreserveSig] int Start();
        [PreserveSig] int Stop();
        [PreserveSig] int Reset();
        [PreserveSig] int SetEventHandle(IntPtr eventHandle);
        [PreserveSig] int GetService(ref Guid riid, [MarshalAs(UnmanagedType.IUnknown)] out object ppv);
    }

    [ComImport, Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IAudioCaptureClient
    {
        [PreserveSig] int GetBuffer(out IntPtr ppData, out uint pNumFramesToRead, out uint pdwFlags, out ulong pu64DevicePosition, out ulong pu64QPCPosition);
        [PreserveSig] int ReleaseBuffer(uint numFramesRead);
        [PreserveSig] int GetNextPacketSize(out uint pNumFramesInNextPacket);
    }
}
