import { useCallback, useEffect, useRef, useState } from "react";

type Props = {
  disabled?: boolean;
  onRecorded: (file: File) => void;
  maxMs?: number;
};

/** Browser MediaRecorder → audio/webm blob for STT. */
export function MicRecorder({ disabled, onRecorded, maxMs = 15000 }: Props) {
  const mediaRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const timerRef = useRef<number | null>(null);
  const [recording, setRecording] = useState(false);
  const [err, setErr] = useState("");
  const [elapsed, setElapsed] = useState(0);

  const clearTimer = useCallback(() => {
    if (timerRef.current != null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const stop = useCallback(() => {
    clearTimer();
    const rec = mediaRef.current;
    if (rec && rec.state !== "inactive") rec.stop();
    mediaRef.current = null;
    setRecording(false);
  }, [clearTimer]);

  useEffect(() => () => stop(), [stop]);

  async function start() {
    setErr("");
    setElapsed(0);
    chunksRef.current = [];
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : "audio/webm";
      const rec = new MediaRecorder(stream, { mimeType: mime });
      mediaRef.current = rec;
      rec.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: mime });
        const file = new File([blob], `voice-${Date.now()}.webm`, { type: mime });
        onRecorded(file);
      };
      rec.start(250);
      setRecording(true);
      const started = Date.now();
      timerRef.current = window.setInterval(() => {
        const ms = Date.now() - started;
        setElapsed(ms);
        if (ms >= maxMs) stop();
      }, 200);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div>
      <div className="row">
        {!recording ? (
          <button className="btn warm" type="button" disabled={disabled} onClick={() => void start()}>
            Record voice
          </button>
        ) : (
          <button className="btn" type="button" onClick={stop}>
            Stop ({(elapsed / 1000).toFixed(1)}s)
          </button>
        )}
        <span className="meta">max {(maxMs / 1000).toFixed(0)}s · webm → STT</span>
      </div>
      {err ? <p className="error">{err}</p> : null}
    </div>
  );
}
