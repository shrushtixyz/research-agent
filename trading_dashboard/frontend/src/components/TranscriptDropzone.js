import React, { useCallback, useRef, useState } from 'react';
import axios from 'axios';

const API_URL = process.env.REACT_APP_API_URL || 'http://localhost:8000/api';

function TranscriptDropzone({ onQueued, onComplete, onError }) {
  const [dragging, setDragging] = useState(false);
  const [status, setStatus] = useState(null);
  const fileInputRef = useRef(null);
  const pollRef = useRef(null);

  const pollIngest = useCallback(
    (ingestId) => {
      if (pollRef.current) clearInterval(pollRef.current);
      pollRef.current = setInterval(async () => {
        try {
          const res = await axios.get(`${API_URL}/ingest/${ingestId}`);
          const st = res.data?.status;
          if (st === 'done') {
            clearInterval(pollRef.current);
            pollRef.current = null;
            setStatus({ type: 'done', tickers: res.data.tickers || [] });
            onComplete?.(res.data.research || {}, ingestId);
            setTimeout(() => setStatus(null), 4000);
          } else if (st === 'error') {
            clearInterval(pollRef.current);
            pollRef.current = null;
            const msg = res.data?.error || 'Analysis failed';
            setStatus({ type: 'error', message: msg });
            onError?.(msg);
          }
        } catch (err) {
          console.error('Poll ingest error:', err);
        }
      }, 1500);
    },
    [onComplete, onError]
  );

  const submitText = useCallback(
    async (text) => {
      const trimmed = (text || '').trim();
      if (trimmed.length < 10) {
        onError?.('Transcript too short');
        return;
      }
      setStatus({ type: 'processing' });
      try {
        const res = await axios.post(`${API_URL}/ingest`, { text: trimmed });
        if (!res.data?.success) {
          throw new Error(res.data?.error || 'Failed to queue transcript');
        }
        onQueued?.(res.data.ingest_id);
        pollIngest(res.data.ingest_id);
      } catch (err) {
        const msg = err.response?.data?.error || err.message || 'Upload failed';
        setStatus({ type: 'error', message: msg });
        onError?.(msg);
      }
    },
    [onQueued, onError, pollIngest]
  );

  const readFile = (file) => {
    const reader = new FileReader();
    reader.onload = (e) => submitText(e.target.result);
    reader.onerror = () => onError?.('Could not read file');
    reader.readAsText(file);
  };

  const onDrop = (e) => {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) {
      readFile(file);
      return;
    }
    const text = e.dataTransfer.getData('text/plain');
    if (text) submitText(text);
  };

  React.useEffect(
    () => () => {
      if (pollRef.current) clearInterval(pollRef.current);
    },
    []
  );

  return (
    <section
      className={`transcript-dropzone ${dragging ? 'dragging' : ''} ${status?.type || ''}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      onClick={() => fileInputRef.current?.click()}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') fileInputRef.current?.click();
      }}
    >
      <input
        ref={fileInputRef}
        type="file"
        accept=".txt,.md,text/plain"
        hidden
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) readFile(file);
          e.target.value = '';
        }}
      />
      <div className="dropzone-inner">
        {status?.type === 'processing' && (
          <>
            <span className="dropzone-icon spinning">⟳</span>
            <p>Analyzing transcript in background…</p>
            <span className="dropzone-hint">Conviction will appear on matching tickers</span>
          </>
        )}
        {status?.type === 'done' && (
          <>
            <span className="dropzone-icon">✓</span>
            <p>
              Updated: {(status.tickers || []).join(', ') || 'portfolio tickers'}
            </p>
          </>
        )}
        {status?.type === 'error' && (
          <>
            <span className="dropzone-icon error">✗</span>
            <p>{status.message}</p>
          </>
        )}
        {!status && (
          <>
            <span className="dropzone-icon">📄</span>
            <p>Drop a transcript here or click to upload</p>
            <span className="dropzone-hint">
              Paste research notes — MU, MRVL, etc. auto-populate on stock cards
            </span>
          </>
        )}
      </div>
    </section>
  );
}

export default TranscriptDropzone;
