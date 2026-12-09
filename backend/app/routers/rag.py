"""REST endpoints for Phase 6 Semantic Search, Vector Indexing, and RAG AI Chatbot."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database.connection import get_db
from app.models.user import User
from app.schemas.rag import (
    ChatSessionCreate,
    ChatSessionDetailRead,
    ChatSessionRead,
    RagChatRequest,
    RagChatResponse,
    RagIndexStatusRead,
    RagReindexResponse,
    SemanticSearchRequest,
    SemanticSearchResponse,
)
from app.services import rag_service

router = APIRouter(prefix="/api/rag", tags=["Semantic Search & AI Chatbot (RAG)"])


@router.get("/status", response_model=RagIndexStatusRead)
def get_rag_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RagIndexStatusRead:
    """Get vector store backend, embedding model, and authorized chunk counts for the current user."""
    return rag_service.get_index_status(current_user, db)


@router.post("/reindex", response_model=RagReindexResponse)
def reindex_knowledge(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RagReindexResponse:
    """Re-index all authorized transcripts, summaries, minutes, decisions, and action items."""
    return rag_service.reindex_user_knowledge(current_user, db)


@router.post("/search", response_model=SemanticSearchResponse)
def search_knowledge(
    payload: SemanticSearchRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SemanticSearchResponse:
    """Run privacy-scoped semantic search across authorized meetings and recordings."""
    return rag_service.semantic_search(payload, current_user, db)


@router.get("/sessions", response_model=list[ChatSessionRead])
def list_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ChatSessionRead]:
    """List the authenticated user's RAG chatbot conversation sessions."""
    return rag_service.list_chat_sessions(current_user, db)


@router.post("/sessions", response_model=ChatSessionRead, status_code=status.HTTP_201_CREATED)
def create_session(
    payload: ChatSessionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionRead:
    """Create a new general or meeting-scoped RAG chatbot session."""
    return rag_service.create_chat_session(current_user, db, payload)


@router.get("/sessions/{session_id}", response_model=ChatSessionDetailRead)
def get_session_detail(
    session_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionDetailRead:
    """Retrieve a RAG chat session along with its full message history and citations."""
    return rag_service.get_chat_session_detail(session_id, current_user, db)


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete a RAG chat session owned by the authenticated user."""
    rag_service.delete_chat_session(session_id, current_user, db)


@router.post("/chat", response_model=RagChatResponse)
def chat_with_meetings(
    payload: RagChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RagChatResponse:
    """Ask a question to MeetMind AI Assistant grounded in authorized meeting records."""
    return rag_service.ask_chatbot(current_user, db, payload)
