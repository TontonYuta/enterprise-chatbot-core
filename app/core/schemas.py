from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ActionCard(BaseModel):
    card_type: str
    title: str
    summary: str
    target_tab: str
    primary_action_label: str
    primary_action_type: str = "NAVIGATE_TAB"
    data: Dict[str, Any] = Field(default_factory=dict)


class RagChunk(BaseModel):
    chunk_id: str
    source_doc: str
    page: Optional[int] = None
    content: str
    score: float = 0.0
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    query: str = Field(..., min_length=1)
    session_id: str = "default"
    user_name: str = "User"
    user_role: str = "staff"
    history: str = ""
    image_base64: Optional[str] = None
    image_mime_type: str = "image/png"
    use_web_search: bool = False


class ChatResponse(BaseModel):
    intent: str
    reply_text: str
    answer_type: str = "rag_answer"
    source_status: str = "grounded"
    confidence: float = 1.0
    session_id: str = "default"
    sources: List[RagChunk] = Field(default_factory=list)
    card: Optional[ActionCard] = None
    tools_used: List[str] = Field(default_factory=list)
    suggested_chips: List[str] = Field(default_factory=list)


class KnowledgeItemInput(BaseModel):
    doc_id: str
    source_doc: str
    page: Optional[int] = None
    content: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class TabRouteConfig(BaseModel):
    tab_id: str
    title: str
    description: str
    action_label: str
    reply_template: str
    open_modal: Optional[str] = None
    prototypes: List[str] = Field(default_factory=list)
    cues: List[str] = Field(default_factory=list)


class EntityEntry(BaseModel):
    canonical_name: str
    aliases: List[str] = Field(default_factory=list)
    category: str = "general"
    summary: str = ""


class BrandingConfig(BaseModel):
    app_title: str = "Enterprise AI Assistant"
    subtitle: str = "Trợ lý tri thức & nghiệp vụ nội bộ"
    primary_color: str = "#0d9488"
    welcome_title: str = "Xin chào! Tôi có thể hỗ trợ gì cho bạn?"


class RolePolicyConfig(BaseModel):
    allowed_tabs: List[str] = Field(default_factory=list)
    allowed_actions: List[str] = Field(default_factory=list)
    allowed_tools: List[str] = Field(default_factory=list)


class DomainPluginConfig(BaseModel):
    plugin_name: str
    domain_description: str
    system_prompt: str
    knowledge_file: str = "knowledge.json"
    docs_dir: str = "docs"
    tools_module: str = "tools.py"
    branding: BrandingConfig = Field(default_factory=BrandingConfig)
    abstention_message: str = (
        "Hiện tại hệ thống chưa tìm thấy tài liệu nội bộ đủ độ tin cậy để trả lời câu hỏi này. "
        "Vui lòng bổ sung thêm ngữ cảnh hoặc kiểm tra lại tài liệu gốc."
    )
    tabs: List[TabRouteConfig] = Field(default_factory=list)
    entities: List[EntityEntry] = Field(default_factory=list)
    phonetic_aliases: Dict[str, str] = Field(default_factory=dict)
    rbac_policies: Dict[str, RolePolicyConfig] = Field(default_factory=dict)
    suggested_chips: List[str] = Field(default_factory=list)
