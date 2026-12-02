export interface BrandingConfig {
  app_title: string;
  subtitle: string;
  primary_color: string;
  welcome_title: string;
}

export interface PluginConfigResponse {
  plugin_name: string;
  domain_description: string;
  branding: BrandingConfig;
  suggested_chips: string[];
  pdf_docs: string[];
  tools: string[];
}

export interface ActionCard {
  card_type: string;
  title: string;
  summary: string;
  target_tab: string;
  primary_action_label: string;
  primary_action_type: string;
  data: Record<string, unknown>;
}

export interface RagChunk {
  chunk_id: string;
  source_doc: string;
  page?: number | null;
  content: string;
  score: number;
  metadata?: Record<string, unknown>;
}

export interface ChatResponsePayload {
  intent: string;
  reply_text: string;
  answer_type: string;
  source_status: string;
  confidence: number;
  session_id: string;
  sources: RagChunk[];
  card?: ActionCard | null;
  tools_used: string[];
  suggested_chips: string[];
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  imagePreview?: string;
  response?: ChatResponsePayload;
}
