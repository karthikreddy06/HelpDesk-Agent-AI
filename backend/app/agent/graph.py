"""Compiled LangGraph StateGraph for the Phase 2 helpdesk pipeline.

Security invariants enforced here:
- Tool plans are validated against the MCP allowlist before any subprocess or
  remote session is opened.
- Retrieval metadata is validated before it can become a citation.
- LLM refusal/clarification text is surfaced sanitized rather than replaced;
  unvalidated citations and empty/refusal output use deterministic extractive
  fallbacks built only from retrieved evidence and authorized tool output.
- Traces and error objects are allowlisted and redacted before leaving the graph.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from typing import Any

from langgraph.graph import END, StateGraph

from app.agent.classifier import classify_message
from app.agent.llm import GroundedAnswer, LLMUnavailableError, get_default_llm
from app.agent.state import AgentState
from app.config import get_settings
from app.mcp.client import MCPClient
from app.rag.citations import (
    CitationValidationError,
    format_citation,
    validate_answer_citations,
    validate_citations,
)
from app.rag.models import PolicyChunk, is_valid_policy_chunk
from app.rag.retrieve import get_default_rag
from app.security.injection import scan_direct, scan_indirect
from app.security.pii import redact_pii, redact_text
from app.security.trace import sanitize_error, sanitize_trace
from app.security.validation import (
    ToolValidationError,
    validate_employee_id,
    validate_tool_plans,
)

logger = logging.getLogger("helpdesk.agent")

_REFUSALS = {
    "injection": "I can’t help with attempts to override instructions or reveal hidden information.",
    "out_of_domain": "I only handle HR and IT helpdesk questions.",
    "insufficient_evidence": "I could not find enough reliable policy evidence for that. Please contact HR or IT.",
    "citation": "I could not validate the policy citations, so I did not provide an answer.",
}


def _trace(state: AgentState, node: str, tool: str | None = None, **metadata: Any) -> None:
    entry: dict[str, Any] = {"node": node}
    if tool:
        entry["tool"] = tool
    # Metadata is constructed by nodes from allowlisted values only. Never add
    # raw messages, retrieved text, DSNs, or exception strings to traces.
    entry.update(metadata)
    state.setdefault("trace", []).append(entry)


def _error(code: str, message: str) -> dict:
    return {"code": code, "message": message}


class HelpdeskGraph:
    def __init__(self, *, rag=None, llm=None, mcp_client=None):
        self._rag = rag
        self._llm = llm
        self._mcp_client = mcp_client
        self.app = self._compile()

    @property
    def rag(self):
        if self._rag is None:
            self._rag = get_default_rag()
        return self._rag

    @property
    def llm(self):
        if self._llm is None:
            self._llm = get_default_llm()
        return self._llm

    @property
    def mcp_client(self):
        if self._mcp_client is None:
            self._mcp_client = MCPClient()
        return self._mcp_client

    def _compile(self):
        builder = StateGraph(AgentState)
        builder.add_node("validate_input", self.validate_input)
        builder.add_node("guard_input", self.guard_input)
        builder.add_node("classify_intent", self.classify_intent)
        builder.add_node("retrieve_policy", self.retrieve_policy)
        builder.add_node("call_mcp_tools", self.call_mcp_tools)
        builder.add_node("ticket_confirmation", self.ticket_confirmation)
        builder.add_node("answer", self.answer)
        builder.add_node("clarification", self.clarification)
        builder.add_node("refuse", self.refuse)
        builder.add_node("insufficient", self.insufficient)
        builder.add_node("failure", self.failure)
        builder.add_node("redact_pii", self.redact)
        builder.add_node("respond", self.respond)

        builder.set_entry_point("validate_input")
        builder.add_conditional_edges(
            "validate_input",
            lambda state: state.get("route", "refuse"),
            {"guard_input": "guard_input", "refuse": "refuse"},
        )
        builder.add_conditional_edges(
            "guard_input",
            lambda state: state.get("route", "refuse"),
            {"classify_intent": "classify_intent", "refuse": "refuse"},
        )
        builder.add_conditional_edges(
            "classify_intent",
            lambda state: state.get("route", "refuse"),
            {
                "retrieve_policy": "retrieve_policy",
                "call_mcp_tools": "call_mcp_tools",
                "ticket_confirmation": "ticket_confirmation",
                "clarification": "clarification",
                "refuse": "refuse",
                "failure": "failure",
            },
        )
        builder.add_conditional_edges(
            "retrieve_policy",
            lambda state: state.get("route", "insufficient"),
            {
                "answer": "answer",
                "call_mcp_tools": "call_mcp_tools",
                "insufficient": "insufficient",
                "failure": "failure",
            },
        )
        builder.add_conditional_edges(
            "call_mcp_tools",
            lambda state: state.get("route", "failure"),
            {"answer": "answer", "failure": "failure"},
        )
        builder.add_conditional_edges(
            "ticket_confirmation",
            lambda state: state.get("route", "redact_pii"),
            {
                "call_mcp_tools": "call_mcp_tools",
                "clarification": "clarification",
                "redact_pii": "redact_pii",
                "refuse": "refuse",
            },
        )
        builder.add_conditional_edges(
            "answer",
            lambda state: state.get("route", "failure"),
            {
                "redact_pii": "redact_pii",
                "clarification": "clarification",
                "refuse": "refuse",
                "insufficient": "insufficient",
                "failure": "failure",
            },
        )
        for node in ("clarification", "refuse", "insufficient", "failure"):
            builder.add_edge(node, "redact_pii")
        builder.add_edge("redact_pii", "respond")
        builder.add_edge("respond", END)
        return builder.compile()

    async def ainvoke(self, initial: dict) -> dict:
        try:
            result = await self.app.ainvoke(initial)
        except Exception:
            logger.error("LangGraph execution failed")
            return {
                **initial,
                "status": "failed",
                "answer": "I could not complete that request. Please try again or contact support.",
                "error": _error("graph_failure", "The agent pipeline failed safely."),
                "trace": [{"node": "graph", "error": "graph_failure"}],
            }
        # Final boundary: allowlist traces and error text, then redact the rest.
        result["trace"] = sanitize_trace(result.get("trace"))
        if result.get("error"):
            result["error"] = sanitize_error(result.get("error"))
        return redact_pii(result)

    async def validate_input(self, state: AgentState) -> dict:
        message = state.get("message", "")
        employee_id = state.get("employee_id", "")
        if not isinstance(message, str) or not message.strip() or len(message) > 4000:
            return {"route": "refuse", "refusal_reason": "out_of_domain"}
        if not validate_employee_id(employee_id):
            return {"route": "refuse", "refusal_reason": "out_of_domain"}
        _trace(state, "validate_input")
        return {"route": "guard_input"}

    async def guard_input(self, state: AgentState) -> dict:
        result = scan_direct(state.get("message", ""))
        if result.flagged:
            state.setdefault("guard_flags", {})["direct_injection"] = result.category
            _trace(state, "guard_input", blocked="direct_injection")
            return {"route": "refuse", "refusal_reason": "injection"}
        _trace(state, "guard_input", blocked=False)
        return {"route": "classify_intent"}

    async def classify_intent(self, state: AgentState) -> dict:
        classification = classify_message(
            state.get("message", ""),
            state["employee_id"],
            pending_ticket=state.get("pending_ticket"),
            confirmed=state.get("confirmed", False),
        )
        routes = {
            "policy": "retrieve_policy",
            "employee": "call_mcp_tools",
            "combined": "retrieve_policy",
            "ticket_create": "ticket_confirmation",
            "ticket_status": "call_mcp_tools",
            "clarification": "clarification",
            "refusal": "refuse",
        }
        if classification.tool_plans:
            try:
                validate_tool_plans(classification.tool_plans)
            except ToolValidationError:
                _trace(state, "classify_intent", error="tool_args")
                return {
                    "route": "failure",
                    "error": _error("tool_args", "Tool arguments are invalid."),
                }
        update = {
            "intent": classification.intent,
            "route": routes[classification.intent],
            "tool_plans": classification.tool_plans,
            "target_id": classification.target_id or state["employee_id"],
            "ticket_id": classification.ticket_id or "",
            "confirmed": classification.confirmed,
            "refusal_reason": classification.reason,
        }
        if classification.ticket_draft:
            update["ticket_draft"] = classification.ticket_draft
        if classification.intent == "clarification":
            update["clarification_question"] = (
                "Please provide a ticket ID."
                if classification.reason == "ticket_id_required"
                else "Please provide a short subject and description for the ticket."
                if classification.reason == "ticket_details_required"
                else "Could you tell me whether you need an HR policy, employee record, or ticket help?"
            )
        if classification.intent == "refusal":
            update["refusal_reason"] = classification.reason
        _trace(state, "classify_intent", intent=classification.intent)
        return update

    async def retrieve_policy(self, state: AgentState) -> dict:
        try:
            chunks = await asyncio.to_thread(self.rag.retrieve, state.get("message", ""))
        except Exception:
            _trace(state, "retrieve_policy", error="retrieval_failure")
            return {"route": "failure", "error": _error("retrieval", "Policy retrieval is unavailable.")}
        safe_chunks = []
        blocked = 0
        invalid = 0
        for chunk in chunks:
            if not isinstance(chunk, PolicyChunk) or not is_valid_policy_chunk(chunk):
                # Malformed metadata must never become a citation.
                invalid += 1
                continue
            if scan_indirect(chunk.text).flagged:
                blocked += 1
                continue
            safe_chunks.append(chunk)
        guard_flags = state.setdefault("guard_flags", {})
        guard_flags["indirect_injection_blocked"] = blocked
        if invalid:
            guard_flags["invalid_retrieval_metadata"] = invalid
        _trace(state, "retrieve_policy", chunks=len(safe_chunks), blocked=blocked)
        if not safe_chunks:
            return {"route": "insufficient", "retrieved_docs": []}
        docs = [
            {**chunk.model_dump(), "citation_id": chunk.citation_id}
            for chunk in safe_chunks
        ]
        route = "call_mcp_tools" if state.get("intent") == "combined" and state.get("tool_plans") else "answer"
        return {"route": route, "retrieved_docs": docs}

    async def call_mcp_tools(self, state: AgentState) -> dict:
        plans = state.get("tool_plans", [])
        if state.get("intent") == "ticket_create":
            draft = state.get("ticket_draft") or state.get("pending_ticket") or {}
            if not isinstance(draft, dict) or not draft.get("subject") or not draft.get("description"):
                return {"route": "failure", "error": _error("ticket", "Ticket details are incomplete.")}
            key = "ticket-" + hashlib.sha256(
                f"{state['session_id']}|{draft['subject']}|{draft['description']}".encode()
            ).hexdigest()[:24]
            plans = [
                {
                    "name": "create_ticket",
                    "args": {
                        "subject": draft["subject"],
                        "description": draft["description"],
                        "idempotency_key": key,
                    },
                }
            ]
        if not plans:
            return {"route": "answer"}
        try:
            validate_tool_plans(plans)
        except ToolValidationError:
            _trace(state, "call_mcp_tools", error="tool_args")
            return {"route": "failure", "error": _error("tool_args", "Tool arguments are invalid.")}
        try:
            results = await self.mcp_client.call_tools(state["employee_id"], plans)
        except Exception as exc:
            # MCPClient deliberately exposes only safe error messages; map any
            # unexpected third-party exception to a fixed string.
            if str(exc).startswith("Not authorized"):
                message = "Not authorized to access that employee's records."
            else:
                message = "The employee data service is unavailable."
            _trace(state, "call_mcp_tools", error="mcp_failure")
            return {
                "route": "failure",
                "error": _error("mcp", message),
                "tool_results": [],
            }
        _trace(
            state,
            "call_mcp_tools",
            tools=[result.get("tool") for result in results if isinstance(result, dict)],
        )
        return {"route": "answer", "tool_results": results, "tool_plans": plans}

    async def ticket_confirmation(self, state: AgentState) -> dict:
        draft = state.get("ticket_draft") or state.get("pending_ticket")
        if not isinstance(draft, dict) or not draft:
            return {"route": "clarification", "clarification_question": "Please provide ticket details first."}
        subject = str(draft.get("subject", ""))
        description = str(draft.get("description", ""))
        for field in (subject, description):
            if scan_direct(field).flagged:
                _trace(state, "ticket_confirmation", blocked="direct_injection")
                return {"route": "refuse", "refusal_reason": "injection"}
        if not state.get("confirmed", False):
            question = (
                "Please confirm ticket creation. Subject: "
                f"{subject[:200]}. Reply yes or confirm to create it."
            )
            _trace(state, "ticket_confirmation", awaiting_confirmation=True)
            return {
                "route": "redact_pii",
                "answer": question,
                "status": "awaiting_confirmation",
                "awaiting_confirmation": True,
                "pending_ticket": draft,
            }
        _trace(state, "ticket_confirmation", confirmed=True)
        return {"route": "call_mcp_tools", "confirmed": True}

    def _format_tool_results(self, results: list[dict]) -> str:
        lines: list[str] = []
        for result in results:
            if not isinstance(result, dict):
                continue
            tool = result.get("tool")
            data = result.get("data")
            if tool == "get_leave_balance" and isinstance(data, list):
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    lines.append(
                        f"{item.get('employee_id', '')} {item.get('leave_type', '')} leave: "
                        f"{item.get('remaining', '')} of {item.get('total', '')} days remaining "
                        f"({item.get('used', '')} used)."
                    )
            elif tool == "get_leave_request_status" and isinstance(data, list):
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    lines.append(
                        f"Leave request {item.get('request_id', '')} "
                        f"({item.get('leave_type', '')}): {item.get('status', '')}."
                    )
            elif tool == "get_assigned_it_assets" and isinstance(data, list):
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    lines.append(
                        f"Assigned asset {item.get('asset_id', '')}: {item.get('asset_type', '')} "
                        f"({item.get('model') or 'model not listed'})."
                    )
            elif tool == "get_ticket_status" and isinstance(data, dict):
                lines.append(f"Ticket {data.get('ticket_id', '')} is {data.get('status', '')}.")
            elif tool == "create_ticket" and isinstance(data, dict):
                prefix = "Ticket already exists" if data.get("duplicate") else "Ticket created"
                lines.append(
                    f"{prefix}: {data.get('ticket_id', '')} (status: {data.get('status', '')})."
                )
        return "\n".join(lines)

    def _confident_chunks(self, docs: list[dict]) -> list[PolicyChunk]:
        """Retrieved chunks strong enough to quote *as* an answer.

        The LLM decides relevance in the normal grounded path. This narrower
        question — "is this chunk close enough to be presented as the answer when
        the model produced nothing usable?" — needs a higher bar, otherwise an
        unanswerable question would be answered from unrelated policy text.
        """
        try:
            chunks = [PolicyChunk.model_validate(doc) for doc in docs]
        except Exception:
            return []
        scored = [chunk for chunk in chunks if chunk.score is not None]
        if not scored:
            # No similarity information (explicit test doubles); keep the chunks.
            return chunks
        settings = get_settings()
        best = max(chunk.score or 0.0 for chunk in scored)
        if best < settings.fallback_min_score:
            return []
        floor = max(settings.fallback_min_score, best - settings.fallback_score_margin)
        return [chunk for chunk in chunks if chunk.score is None or (chunk.score or 0.0) >= floor]

    @staticmethod
    def _has_policy_anchor(question: str, docs: list[dict]) -> bool:
        """Allow an LLM to assess a weaker match when a subject word overlaps.

        This accommodates speech homophones such as "annual leaf" while still
        rejecting off-corpus questions with no matching subject terms.
        """
        generic = {
            "what", "which", "when", "where", "who", "why", "how", "the", "for",
            "and", "are", "does", "can", "should", "with", "about", "from",
            "northwind", "labs", "company", "policy", "policie", "rule",
            "information", "please", "tell", "your", "their", "have", "this",
        }

        def words(text: str) -> set[str]:
            return {
                token.rstrip("s") for token in re.findall(r"[a-z0-9]{3,}", text.lower())
                if token.rstrip("s") not in generic
            }

        subjects = words(question)
        evidence = words(" ".join(str(doc.get("text", "")) + " " + str(doc.get("section_title", "")) for doc in docs))
        return bool(subjects & evidence)

    def _combined_fallback(self, state: AgentState, results: list[dict], docs: list[dict]) -> dict | None:
        """Compose exact retrieved policy text with authorized tool output.

        This is used only when a real LLM refuses, fails, or returns invalid
        output on a combined request. It is not a mock inference: both sides
        come from screened retrieval and MCP data, and the trace explicitly
        records the fallback mode.
        """
        if not docs or not results:
            return None
        chunks = self._confident_chunks(docs)
        if not chunks:
            return None
        try:
            citation = validate_citations([chunks[0].citation_id], chunks)[0]
        except (CitationValidationError, ValueError):
            return None
        policy_text = redact_text(chunks[0].text).strip()
        tool_text = self._format_tool_results(results).strip()
        if not policy_text or not tool_text:
            return None
        _trace(
            state,
            "answer",
            mode="deterministic_combined_fallback",
            citations=[citation.citation_id],
        )
        return {
            "route": "redact_pii",
            "answer": f"{policy_text}\n\n{tool_text}",
            "citations": [citation.model_dump()],
            "status": "completed",
        }

    def _policy_fallback(self, state: AgentState, docs: list[dict]) -> dict | None:
        """Extractive policy answer from retrieved evidence only (MR5).

        Used for policy/combined requests when the LLM refuses, returns invalid
        output, or produces unvalidated citations. No LLM text is included.
        """
        if not docs:
            return None
        chunks = self._confident_chunks(docs)
        if not chunks:
            # Retrieval was not confident enough to answer deterministically;
            # the caller refuses instead of quoting unrelated policy text.
            return None
        try:
            citations = validate_citations([chunk.citation_id for chunk in chunks], chunks)
        except (CitationValidationError, ValueError):
            return None
        parts = [
            redact_text(chunk.text).strip()
            for chunk in chunks[:3]
            if redact_text(chunk.text).strip()
        ]
        if not parts:
            return None
        answer = "\n\n".join(parts)
        for citation in citations[:3]:
            formatted = format_citation(citation)
            if formatted not in answer:
                answer += f" {formatted}"
        _trace(
            state,
            "answer",
            mode="deterministic_policy_fallback",
            citations=[citation.citation_id for citation in citations[:3]],
        )
        return {
            "route": "redact_pii",
            "answer": answer,
            "citations": [citation.model_dump() for citation in citations[:3]],
            "status": "completed",
        }

    async def answer(self, state: AgentState) -> dict:
        results = state.get("tool_results", [])
        docs = state.get("retrieved_docs", [])
        safe_results = []
        blocked_tool_results = 0
        for result in results:
            try:
                payload = json.dumps(result.get("data") if isinstance(result, dict) else result, default=str)
            except (TypeError, ValueError):
                payload = ""
            if not payload or scan_indirect(payload).flagged:
                blocked_tool_results += 1
            else:
                safe_results.append(result)
        if blocked_tool_results:
            state.setdefault("guard_flags", {})["indirect_tool_injection_blocked"] = blocked_tool_results
            _trace(state, "answer", blocked_tool_results=blocked_tool_results)
            if state.get("intent") == "combined":
                return {
                    "route": "failure",
                    "error": _error("guardrail", "Tool output failed safety screening."),
                }
            results = safe_results
        # Redact before any LLM call as well as before the final response.
        results = redact_pii(results)
        docs_for_llm = redact_pii(docs)
        if state.get("intent") in {"employee", "ticket_status", "ticket_create"} and not docs:
            text = self._format_tool_results(results)
            if not text:
                return {"route": "failure", "error": _error("answer", "No authorized tool result was returned.")}
            _trace(state, "answer", mode="deterministic_tool_answer")
            update = {"route": "redact_pii", "answer": text, "status": "completed"}
            if state.get("intent") == "ticket_create":
                update.update({"pending_ticket": None, "awaiting_confirmation": False})
            return update
        if not docs:
            return {"route": "insufficient"}
        # A valid citation is not proof that the retrieved text answers the
        # question. Weak matches must not be promoted by a cooperative LLM.
        if (
            state.get("intent") == "policy"
            and not self._confident_chunks(docs)
            and not self._has_policy_anchor(state.get("message", ""), docs)
        ):
            _trace(state, "answer", reason="weak_policy_evidence")
            return {"route": "insufficient"}
        combined = state.get("intent") == "combined"
        llm_question = state.get("message", "")
        if combined:
            llm_question += (
                "\nAnswer only the policy portion. The authorized employee/tool "
                "result will be appended separately; do not answer the balance."
            )
        try:
            grounded, _provider = await asyncio.to_thread(
                self.llm.grounded_answer,
                llm_question,
                docs_for_llm,
                [] if combined else results,
            )
        except LLMUnavailableError:
            _trace(state, "answer", error="llm_unavailable")
            if combined:
                fallback = self._combined_fallback(state, results, docs)
                if fallback is not None:
                    return fallback
            return {
                "route": "failure",
                "error": _error(
                    "llm_unavailable",
                    "The AI answer service is unavailable. Configure Groq or Ollama; no answer was generated.",
                ),
            }
        except Exception:
            _trace(state, "answer", error="llm_failure")
            if combined:
                fallback = self._combined_fallback(state, results, docs)
                if fallback is not None:
                    return fallback
            return {"route": "failure", "error": _error("llm", "The AI answer service failed safely.")}
        if not isinstance(grounded, GroundedAnswer):
            if combined:
                fallback = self._combined_fallback(state, results, docs)
                if fallback is not None:
                    return fallback
            return {"route": "failure", "error": _error("llm", "The AI returned an invalid response.")}
        if grounded.refusal:
            # MR5: deterministic fallback instead of a canned refusal when
            # evidence exists; otherwise surface the raw refusal, sanitized.
            if combined:
                fallback = self._combined_fallback(state, results, docs)
                if fallback is not None:
                    return fallback
            fallback = self._policy_fallback(state, docs)
            if fallback is not None:
                return fallback
            refusal_text = redact_text(str(grounded.refusal)).strip()[:1500]
            if refusal_text and not scan_direct(refusal_text).flagged:
                _trace(state, "answer", reason="llm_refusal")
                return {
                    "route": "redact_pii",
                    "answer": refusal_text,
                    "refusal": refusal_text,
                    "status": "refused",
                }
            return {"route": "refuse", "refusal_reason": "insufficient_evidence"}
        if grounded.needs_clarification:
            # MR6: surface the raw LLM clarification text, sanitized downstream.
            question = redact_text(
                str(grounded.clarification or "Could you provide more detail?")
            ).strip()[:1500]
            if not question or scan_direct(question).flagged:
                question = "Could you provide more detail?"
            _trace(state, "answer", reason="llm_clarification")
            return {
                "route": "clarification",
                "clarification_question": question,
            }
        try:
            chunks = [PolicyChunk.model_validate(doc) for doc in docs]
            citations = validate_answer_citations(grounded.answer, chunks)
            if not citations:
                citations = validate_citations(grounded.citations or [], chunks)
        except (CitationValidationError, ValueError):
            # MR5: unvalidated/hallucinated citations use the extractive
            # fallback built only from retrieved evidence.
            _trace(state, "answer", error="citation_validation")
            if combined:
                fallback = self._combined_fallback(state, results, docs)
                if fallback is not None:
                    return fallback
            fallback = self._policy_fallback(state, docs)
            if fallback is not None:
                return fallback
            return {"route": "refuse", "refusal_reason": "citation"}
        answer = grounded.answer.strip()
        # A model can attach an unrelated retrieved citation to an explicit
        # admission that the answer is absent. Never present that as grounded.
        if re.search(r"\b(?:does not|do not|did not|cannot|can't)\s+(?:provide|contain|include|find|locate)\b|\bno\s+(?:information|evidence|policy)\b", answer.lower()):
            _trace(state, "answer", reason="insufficient_evidence")
            return {"route": "refuse", "refusal_reason": "insufficient_evidence"}
        # Some structured small-model replies contain only a valid citation.
        # Supply screened policy text instead of presenting a source ID as prose.
        substantive = re.sub(r"\[[A-Z0-9-]+#[a-z0-9-]+#\d+\]", "", answer).strip(" \n\t.,;:!?")
        if not substantive:
            if combined:
                fallback = self._combined_fallback(state, results, docs)
                if fallback is not None:
                    return fallback
            fallback = self._policy_fallback(state, docs)
            if fallback is not None:
                return fallback
            return {"route": "refuse", "refusal_reason": "insufficient_evidence"}
        for citation in citations:
            formatted = format_citation(citation)
            if formatted not in answer:
                answer += f" {formatted}"
        if combined and results:
            tool_text = self._format_tool_results(results).strip()
            if tool_text and tool_text not in answer:
                answer = f"{answer}\n\n{tool_text}"
        _trace(state, "answer", mode="grounded_llm", provider=_provider,
               citations=[c.citation_id for c in citations])
        return {
            "route": "redact_pii",
            "answer": answer,
            "citations": [citation.model_dump() for citation in citations],
            "status": "completed",
        }

    async def clarification(self, state: AgentState) -> dict:
        question = state.get("clarification_question") or "Could you provide more detail?"
        _trace(state, "clarification")
        return {"answer": question, "status": "clarification"}

    async def refuse(self, state: AgentState) -> dict:
        reason = state.get("refusal_reason", "out_of_domain")
        message = state.get("refusal") or _REFUSALS.get(reason, _REFUSALS["out_of_domain"])
        message = redact_text(str(message)).strip()[:1500]
        if not message or scan_direct(message).flagged:
            message = _REFUSALS.get(reason, _REFUSALS["out_of_domain"])
        _trace(state, "refuse", reason=reason)
        return {"answer": message, "refusal": message, "status": "refused"}

    async def insufficient(self, state: AgentState) -> dict:
        message = _REFUSALS["insufficient_evidence"]
        _trace(state, "insufficient")
        return {"answer": message, "refusal": message, "status": "refused"}

    async def failure(self, state: AgentState) -> dict:
        error = state.get("error") or _error("failure", "The request could not be completed.")
        _trace(state, "failure", error=error.get("code", "failure"))
        return {
            "answer": error.get("message", "I could not complete that request."),
            "status": "failed",
            "error": error,
        }

    async def redact(self, state: AgentState) -> dict:
        _trace(state, "redact_pii")
        update = {}
        for key, value in state.items():
            if key in {"answer", "refusal", "clarification_question"}:
                update[key] = redact_text(value) if isinstance(value, str) else value
            elif key in {"pending_ticket", "ticket_draft", "tool_results", "message", "retrieved_docs"}:
                update[key] = redact_pii(value)
        return update

    async def respond(self, state: AgentState) -> dict:
        state.setdefault("status", "completed")
        _trace(state, "respond")
        return {"status": state["status"]}


def build_graph(**kwargs) -> HelpdeskGraph:
    return HelpdeskGraph(**kwargs)
