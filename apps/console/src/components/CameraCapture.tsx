import { useCallback, useEffect, useRef, useState } from "react";

type Props = {
  disabled?: boolean;
  facingMode?: "user" | "environment";
  onCapture: (file: File, previewUrl: string) => void;
  captureLabel?: string;
};

/** Live webcam preview + JPEG capture for Face / Vision labs. */
export function CameraCapture({
  disabled,
  facingMode = "user",
  onCapture,
  captureLabel = "Capture",
}: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [live, setLive] = useState(false);
  const [err, setErr] = useState("");

  const stop = useCallback(() => {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setLive(false);
  }, []);

  const start = useCallback(async () => {
    setErr("");
    stop();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setLive(true);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setLive(false);
    }
  }, [facingMode, stop]);

  useEffect(() => () => stop(), [stop]);

  function capture() {
    const video = videoRef.current;
    if (!video || !live) return;
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth || 640;
    canvas.height = video.videoHeight || 480;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    canvas.toBlob(
      (blob) => {
        if (!blob) return;
        const file = new File([blob], `capture-${Date.now()}.jpg`, { type: "image/jpeg" });
        const url = URL.createObjectURL(blob);
        onCapture(file, url);
      },
      "image/jpeg",
      0.92,
    );
  }

  return (
    <div>
      <div className="canvas-wrap" style={{ width: "100%", background: "#000" }}>
        <video ref={videoRef} playsInline muted style={{ width: "100%", display: "block" }} />
      </div>
      <div className="row" style={{ marginTop: "0.75rem" }}>
        {!live ? (
          <button className="btn" type="button" disabled={disabled} onClick={() => void start()}>
            Start camera
          </button>
        ) : (
          <>
            <button className="btn" type="button" disabled={disabled} onClick={capture}>
              {captureLabel}
            </button>
            <button className="btn secondary" type="button" onClick={stop}>
              Stop
            </button>
          </>
        )}
      </div>
      {err ? <p className="error">{err}</p> : null}
      {!live && !err ? (
        <p className="hint" style={{ marginTop: "0.5rem" }}>
          Needs camera permission. File upload still works as fallback.
        </p>
      ) : null}
    </div>
  );
}
