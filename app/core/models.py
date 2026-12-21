"""Request schemas used by the KAIZEN API."""

from typing import Optional

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=10000)
    conversation_id: Optional[str] = Field(default=None, max_length=64)
    deep_research: bool = False
    response_style: str = Field(default="concise", pattern="^(concise|balanced|detailed)$")


class ConversationCreateRequest(BaseModel):
    title: Optional[str] = Field(default="New Conversation", max_length=120)


class ConversationUpdateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)


class MemoryCreateRequest(BaseModel):
    memory_key: str = Field(..., min_length=1, max_length=100)
    memory_value: str = Field(..., min_length=1, max_length=5000)
    category: Optional[str] = Field(default="general", max_length=40)
    importance: Optional[int] = Field(default=3, ge=1, le=5)


class MemoryUpdateRequest(BaseModel):
    memory_value: str = Field(..., min_length=1, max_length=5000)
    category: Optional[str] = Field(default=None, max_length=40)


class SettingsUpdateRequest(BaseModel):
    model: Optional[str] = Field(default=None, min_length=1, max_length=80)
    embedding_model: Optional[str] = Field(default=None, min_length=1, max_length=80)
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(default=None, ge=32, le=4096)
    context_size: Optional[int] = Field(default=None, ge=512, le=32768)
    web_search_enabled: Optional[bool] = None
    memory_enabled: Optional[bool] = None
    history_enabled: Optional[bool] = None
    rag_enabled: Optional[bool] = None
    voice_enabled: Optional[bool] = None
    keep_alive: Optional[str] = Field(default=None, min_length=1, max_length=20)
    language: Optional[str] = Field(default=None, pattern="^(English|Tamil|Hindi)$")
    theme: Optional[str] = Field(default=None, pattern="^(dark|light|system)$")
    font_size: Optional[str] = Field(default=None, pattern="^(small|medium|large)$")
    sidebar_preference: Optional[str] = Field(default=None, pattern="^(expanded|collapsed)$")
    enter_to_send: Optional[bool] = None
    assistant_name: Optional[str] = Field(default=None, min_length=1, max_length=40)
    response_length: Optional[str] = Field(default=None, pattern="^(Concise|Balanced|Detailed)$")
    response_animation_speed: Optional[str] = Field(default=None, pattern="^(fast|normal|relaxed)$")
    tone: Optional[str] = Field(default=None, pattern="^(Balanced|Friendly|Professional|Technical)$")
    custom_instructions: Optional[str] = Field(default=None, max_length=2000)
    notifications: Optional[bool] = None


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)


class RagQueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000)
    top_k: int = Field(default=4, ge=1, le=10)


class FeedbackRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=5000)
    answer: str = Field(..., min_length=1, max_length=10000)
    rating: str = Field(..., pattern="^(correct|incorrect)$")
    correction: Optional[str] = Field(default=None, max_length=5000)
    failure_category: Optional[str] = Field(default=None, max_length=40)
    conversation_id: Optional[str] = Field(default=None, max_length=64)


class ActionRequest(BaseModel):
    action: str = Field(..., min_length=1, max_length=50)
    target: str = Field(..., min_length=1, max_length=500)
    explanation: Optional[str] = Field(default=None, max_length=500)


class ActionConfirmRequest(BaseModel):
    action_id: str = Field(..., min_length=1, max_length=64)
    approved: bool


class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=1, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=160)


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=20, max_length=4096)
    password: str = Field(..., min_length=8, max_length=128)


class FirebaseSessionRequest(BaseModel):
    id_token: str = Field(..., min_length=20, max_length=10000)
