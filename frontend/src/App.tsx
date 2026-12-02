import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  BarChart3,
  Bot,
  FileText,
  Globe,
  ImagePlus,
  Mic,
  MicOff,
  Radio,
  Send,
  Sparkles,
  Wrench,
  X,
} from 'lucide-react';
import type {
  ChatMessage,
  ChatResponsePayload,
  PluginConfigResponse,
  RagChunk,
  TelemetrySummary,
} from './types';

function readFileAsBase64(file: File): Promise<{ b64: string; mime: string; dataUrl: string }> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = String(reader.result || '');
      const b64 = dataUrl.includes(',') ? dataUrl.split(',')[1] : dataUrl;
      resolve({ b64, mime: file.type || 'image/png', dataUrl });
    };
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

export default function App() {
  const [config, setConfig] = useState<PluginConfigResponse | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [statusText, setStatusText] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);
  const [selectedSource, setSelectedSource] = useState<RagChunk | null>(null);
  const [attachedImage, setAttachedImage] = useState<{
    b64: string;
    mime: string;
    dataUrl: string;
  } | null>(null);
  const [isListening, setIsListening] = useState(false);
  const [useWebSearch, setUseWebSearch] = useState(false);
  const [liveActive, setLiveActive] = useState(false);
  const [telemetryOpen, setTelemetryOpen] = useState(false);
  const [telemetry, setTelemetry] = useState<TelemetrySummary | null>(null);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const recognitionRef = useRef<any>(null);
  const autoSendTimerRef = useRef<number | null>(null);
  const liveWsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    fetch('/api/v1/config')
      .then((r) => (r.ok ? r.json() : null))
      .then((data: PluginConfigResponse | null) => {
        if (data) {
          setConfig(data);
          document.title = data.branding.app_title;
        }
      })
      .catch(() => {});
  }, []);

  useLayoutEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'auto' });
  }, [messages.length, statusText]);

  const openTelemetry = async () => {
    setTelemetryOpen(true);
    try {
      const res = await fetch('/api/v1/telemetry');
      if (res.ok) setTelemetry(await res.json());
    } catch {
      // keep existing state
    }
  };

  const toggleLiveVoice = async () => {
    if (liveActive && liveWsRef.current) {
      liveWsRef.current.close();
      liveWsRef.current = null;
      setLiveActive(false);
      return;
    }
    try {
      const cfgRes = await fetch('/api/v1/live/config');
      const cfg = await cfgRes.json();
      if (!cfg.enabled) {
        setToastMsg('Live Voice cần cấu hình GEMINI_API_KEY ở backend.');
        return;
      }
      const wsUrl =
        cfg.ws_url.startsWith('ws://') || cfg.ws_url.startsWith('wss://')
          ? cfg.ws_url
          : `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}${cfg.ws_url}`;
      const ws = new WebSocket(wsUrl);
      ws.onopen = () => setLiveActive(true);
      ws.onclose = () => {
        setLiveActive(false);
        liveWsRef.current = null;
      };
      ws.onerror = () => {
        setLiveActive(false);
        setToastMsg('Không thể kết nối Live Voice WebSocket.');
      };
      liveWsRef.current = ws;
    } catch {
      setToastMsg('Không thể lấy cấu hình Live Voice.');
    }
  };

  const sendMessage = async (overrideText?: string) => {
    const query = (overrideText ?? input).trim();
    if ((!query && !attachedImage) || isSending) return;

    const finalQuery = query || 'Phân tích hình ảnh đính kèm';
    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      role: 'user',
      text: finalQuery,
      imagePreview: attachedImage?.dataUrl,
    };

    const imagePayload = attachedImage;
    setMessages((prev) => [...prev, userMsg]);
    if (!overrideText) setInput('');
    setAttachedImage(null);
    setIsSending(true);
    setStatusText('Đang xử lý...');

    try {
      const resp = await fetch('/api/v1/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          query: finalQuery,
          session_id: 'web-session',
          image_base64: imagePayload?.b64 ?? null,
          image_mime_type: imagePayload?.mime ?? 'image/png',
          use_web_search: useWebSearch,
        }),
      });

      const reader = resp.body?.getReader();
      if (!reader) throw new Error('Stream unavailable');
      const decoder = new TextDecoder();
      let buffer = '';
      let donePayload: ChatResponsePayload | null = null;

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split('\n\n');
        buffer = events.pop() || '';
        for (const evt of events) {
          const line = evt.trim();
          if (!line.startsWith('data:')) continue;
          const parsed = JSON.parse(line.slice(5).trim());
          if (parsed.type === 'status') {
            setStatusText(parsed.step);
          } else if (parsed.type === 'done') {
            donePayload = parsed.payload;
          }
        }
      }

      if (donePayload) {
        setMessages((prev) => [
          ...prev,
          {
            id: `a-${Date.now()}`,
            role: 'assistant',
            text: donePayload!.reply_text,
            response: donePayload!,
          },
        ]);
      }
    } catch {
      setMessages((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          role: 'assistant',
          text: 'Không thể kết nối tới backend API. Vui lòng kiểm tra server đang chạy.',
        },
      ]);
    } finally {
      setIsSending(false);
      setStatusText(null);
    }
  };

  const toggleMic = () => {
    const SpeechRec = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRec) {
      setToastMsg('Trình duyệt hiện tại không hỗ trợ nhận diện giọng nói.');
      return;
    }
    if (isListening && recognitionRef.current) {
      recognitionRef.current.stop();
      setIsListening(false);
      return;
    }

    const rec = new SpeechRec();
    rec.lang = 'vi-VN';
    rec.interimResults = true;
    rec.continuous = true;
    rec.onresult = (event: any) => {
      let transcript = '';
      for (let i = 0; i < event.results.length; i += 1) {
        transcript += event.results[i][0].transcript;
      }
      setInput(transcript.trim());
      if (autoSendTimerRef.current) window.clearTimeout(autoSendTimerRef.current);
      autoSendTimerRef.current = window.setTimeout(() => {
        rec.stop();
        setIsListening(false);
        if (transcript.trim()) {
          void sendMessage(transcript.trim());
        }
      }, 1400);
    };
    rec.onerror = () => setIsListening(false);
    rec.onend = () => setIsListening(false);
    recognitionRef.current = rec;
    rec.start();
    setIsListening(true);
  };

  const handlePaste = async (e: React.ClipboardEvent) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    for (const item of items) {
      if (item.type.startsWith('image/')) {
        const file = item.getAsFile();
        if (file) {
          setAttachedImage(await readFileAsBase64(file));
        }
      }
    }
  };

  const primaryColor = config?.branding.primary_color || '#0d9488';

  return (
    <div className="h-screen flex flex-col bg-slate-50">
      {/* Header */}
      <header className="shrink-0 bg-white border-b border-slate-200 px-4 py-2.5 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div
            className="w-8 h-8 rounded-lg text-white flex items-center justify-center shrink-0"
            style={{ backgroundColor: primaryColor }}
          >
            <Bot className="w-4 h-4" />
          </div>
          <div>
            <h1 className="text-sm font-bold text-slate-900">
              {config?.branding.app_title || 'Enterprise Chatbot Core'}
            </h1>
            <p className="text-xs text-slate-500">
              {config?.branding.subtitle || 'Plugin-driven RAG & Tool Assistant'}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-600">
          {config && (
            <>
              <span className="hidden sm:inline px-2 py-0.5 rounded bg-slate-100 border border-slate-200">
                PDF: {config.pdf_docs.length}
              </span>
              <span className="hidden sm:inline px-2 py-0.5 rounded bg-slate-100 border border-slate-200">
                Tools: {config.tools.length}
              </span>
            </>
          )}
          <button
            type="button"
            onClick={() => void openTelemetry()}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 font-medium cursor-pointer"
          >
            <BarChart3 className="w-3.5 h-3.5" />
            Telemetry
          </button>
        </div>
      </header>

      {toastMsg && (
        <div className="bg-amber-50 border-b border-amber-200 px-4 py-1.5 text-xs text-amber-800 flex justify-between items-center">
          <span>{toastMsg}</span>
          <button type="button" onClick={() => setToastMsg(null)} className="cursor-pointer">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Main Split Area */}
      <div className="flex-1 min-h-0 flex">
        <main className={`flex-1 min-w-0 flex flex-col ${selectedSource ? 'lg:w-1/2' : 'w-full'}`}>
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {messages.length === 0 ? (
              <div className="max-w-2xl mx-auto mt-10 text-center space-y-4">
                <div
                  className="w-12 h-12 rounded-2xl mx-auto text-white flex items-center justify-center shadow-sm"
                  style={{ backgroundColor: primaryColor }}
                >
                  <Sparkles className="w-6 h-6" />
                </div>
                <h2 className="text-lg font-bold text-slate-900">
                  {config?.branding.welcome_title || 'Xin chào! Tôi có thể hỗ trợ gì cho bạn?'}
                </h2>
                <p className="text-sm text-slate-500">{config?.domain_description}</p>
                <div className="flex flex-wrap justify-center gap-2 pt-2">
                  {(config?.suggested_chips || []).map((chip) => (
                    <button
                      key={chip}
                      type="button"
                      onClick={() => void sendMessage(chip)}
                      className="text-xs px-3 py-1.5 rounded-full bg-white border border-slate-200 text-slate-700 hover:border-teal-500 hover:text-teal-700 transition cursor-pointer"
                    >
                      {chip}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="max-w-3xl mx-auto space-y-4">
                {messages.map((m) => (
                  <div
                    key={m.id}
                    className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}
                  >
                    <div
                      className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm shadow-xs ${
                        m.role === 'user'
                          ? 'bg-teal-600 text-white'
                          : 'bg-white border border-slate-200 text-slate-800'
                      }`}
                    >
                      {m.imagePreview && (
                        <img
                          src={m.imagePreview}
                          alt="Uploaded"
                          className="max-h-44 rounded-lg mb-2 border border-white/20"
                        />
                      )}
                      <div className="whitespace-pre-wrap leading-relaxed">{m.text}</div>

                      {m.response?.tools_used && m.response.tools_used.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {m.response.tools_used.map((t) => (
                            <span
                              key={t}
                              className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-200"
                            >
                              <Wrench className="w-3 h-3" />
                              {t}
                            </span>
                          ))}
                        </div>
                      )}

                      {m.response?.card && (
                        <div className="mt-2.5 p-3 rounded-xl bg-teal-50 border border-teal-200 space-y-1.5">
                          <div className="text-xs font-bold text-teal-900">
                            {m.response.card.title}
                          </div>
                          <p className="text-xs text-teal-800">{m.response.card.summary}</p>
                          <button
                            type="button"
                            onClick={() =>
                              setToastMsg(
                                `ActionCard triggered -> targetTab: "${m.response?.card?.target_tab}"`
                              )
                            }
                            className="text-xs font-semibold px-3 py-1 rounded-lg bg-teal-600 text-white hover:bg-teal-700 cursor-pointer"
                          >
                            {m.response.card.primary_action_label}
                          </button>
                        </div>
                      )}

                      {m.response?.sources && m.response.sources.length > 0 && (
                        <div className="mt-2.5 pt-2 border-t border-slate-100 flex flex-wrap gap-1.5">
                          {m.response.sources.map((src) => (
                            <button
                              key={src.chunk_id}
                              type="button"
                              onClick={() => setSelectedSource(src)}
                              className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded bg-slate-100 hover:bg-teal-50 text-slate-700 hover:text-teal-700 border border-slate-200 cursor-pointer"
                            >
                              <FileText className="w-3 h-3" />
                              {src.source_doc}
                              {src.page ? ` · tr.${src.page}` : ''}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
                {statusText && (
                  <div className="text-xs text-slate-500 italic px-2">{statusText}</div>
                )}
                <div ref={messagesEndRef} />
              </div>
            )}
          </div>

          {/* Input Bar */}
          <div className="shrink-0 bg-white border-t border-slate-200 p-3">
            <div className="max-w-3xl mx-auto space-y-2">
              {attachedImage && (
                <div className="inline-flex items-center gap-2 bg-slate-100 border border-slate-200 rounded-lg p-1.5">
                  <img src={attachedImage.dataUrl} alt="Preview" className="h-10 rounded" />
                  <button
                    type="button"
                    onClick={() => setAttachedImage(null)}
                    className="p-1 text-slate-500 hover:text-slate-800 cursor-pointer"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/*"
                  className="hidden"
                  onChange={async (e) => {
                    const f = e.target.files?.[0];
                    if (f) setAttachedImage(await readFileAsBase64(f));
                    e.target.value = '';
                  }}
                />
                <button
                  type="button"
                  onClick={() => setUseWebSearch((v) => !v)}
                  className={`px-2.5 py-2 rounded-lg border text-xs font-medium inline-flex items-center gap-1 cursor-pointer ${
                    useWebSearch
                      ? 'bg-sky-50 border-sky-300 text-sky-700'
                      : 'border-slate-200 text-slate-600 hover:bg-slate-100'
                  }`}
                  title="Bật/tắt tìm kiếm Web"
                >
                  <Globe className="w-3.5 h-3.5" />
                  Tìm Web
                </button>
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  className="p-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-100 cursor-pointer"
                  title="Tải ảnh lên"
                >
                  <ImagePlus className="w-4 h-4" />
                </button>
                <button
                  type="button"
                  onClick={toggleMic}
                  className={`p-2 rounded-lg border cursor-pointer ${
                    isListening
                      ? 'bg-rose-50 border-rose-300 text-rose-600'
                      : 'border-slate-200 text-slate-600 hover:bg-slate-100'
                  }`}
                  title="Nhập bằng giọng nói"
                >
                  {isListening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
                </button>
                <button
                  type="button"
                  onClick={() => void toggleLiveVoice()}
                  className={`px-2.5 py-2 rounded-lg border text-xs font-medium inline-flex items-center gap-1 cursor-pointer ${
                    liveActive
                      ? 'bg-emerald-50 border-emerald-300 text-emerald-700'
                      : 'border-slate-200 text-slate-600 hover:bg-slate-100'
                  }`}
                  title="Gemini Live Voice"
                >
                  <Radio className="w-3.5 h-3.5" />
                  {liveActive ? 'Đang Live' : 'Live Voice'}
                </button>
                <input
                  type="text"
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onPaste={handlePaste}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      void sendMessage();
                    }
                  }}
                  placeholder="Nhập câu hỏi, dán ảnh (Ctrl+V) hoặc bấm Micro..."
                  className="flex-1 min-w-[180px] px-3 py-2 text-sm rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
                <button
                  type="button"
                  disabled={isSending}
                  onClick={() => void sendMessage()}
                  className="px-3.5 py-2 rounded-lg text-white text-sm font-semibold disabled:opacity-50 cursor-pointer flex items-center gap-1.5"
                  style={{ backgroundColor: primaryColor }}
                >
                  <Send className="w-4 h-4" />
                  Gửi
                </button>
              </div>
            </div>
          </div>
        </main>

        {/* Split-Screen Source / PDF Viewer */}
        {selectedSource && (
          <aside className="w-full lg:w-1/2 border-l border-slate-200 bg-white flex flex-col">
            <div className="px-4 py-2.5 border-b border-slate-200 flex items-center justify-between">
              <div className="min-w-0">
                <p className="text-xs font-bold text-slate-800 truncate">
                  {selectedSource.source_doc}
                  {selectedSource.page ? ` · Trang ${selectedSource.page}` : ''}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedSource(null)}
                className="p-1 text-slate-500 hover:text-slate-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="flex-1 min-h-0 overflow-auto p-4 space-y-3">
              {selectedSource.metadata?.pdf_filename ? (
                <iframe
                  title={selectedSource.source_doc}
                  src={`/api/v1/pdf/${encodeURIComponent(String(selectedSource.metadata.pdf_filename))}${
                    selectedSource.page ? `#page=${selectedSource.page}` : ''
                  }`}
                  className="w-full h-full min-h-[500px] rounded border border-slate-200"
                />
              ) : (
                <div className="p-4 rounded-xl bg-amber-50/70 border border-amber-200 text-sm text-slate-800 leading-relaxed">
                  {selectedSource.content}
                </div>
              )}
            </div>
          </aside>
        )}
      </div>

      {/* Telemetry Modal */}
      {telemetryOpen && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/50 flex items-center justify-center p-4"
          onClick={() => setTelemetryOpen(false)}
        >
          <div
            className="bg-white rounded-xl max-w-2xl w-full p-4 shadow-xl space-y-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-200 pb-2">
              <h3 className="text-sm font-bold text-slate-900">Telemetry & Grounding Monitor</h3>
              <button type="button" onClick={() => setTelemetryOpen(false)} className="cursor-pointer">
                <X className="w-4 h-4 text-slate-500" />
              </button>
            </div>
            {telemetry ? (
              <>
                <div className="grid grid-cols-3 gap-2 text-center">
                  <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                    <div className="text-[11px] text-slate-500">Tổng lượt hỏi</div>
                    <div className="text-base font-bold text-slate-900">{telemetry.total_requests}</div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                    <div className="text-[11px] text-slate-500">Latency TB</div>
                    <div className="text-base font-bold text-slate-900">{telemetry.avg_latency_ms} ms</div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                    <div className="text-[11px] text-slate-500">Tỷ lệ Grounded</div>
                    <div className="text-base font-bold text-teal-700">{telemetry.grounded_rate}%</div>
                  </div>
                </div>
                <div className="max-h-60 overflow-y-auto space-y-1.5 text-xs">
                  {telemetry.recent_logs.map((log) => (
                    <div
                      key={log.id}
                      className="flex items-center justify-between px-2.5 py-1.5 rounded bg-slate-50 border border-slate-200"
                    >
                      <span className="font-semibold text-slate-800">{log.intent}</span>
                      <span className="text-slate-500">{log.source_status}</span>
                      <span className="text-slate-600">{log.latency_ms} ms</span>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <p className="text-xs text-slate-500">Đang tải dữ liệu...</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
