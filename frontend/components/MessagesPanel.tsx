"use client";

import { useCallback, useEffect, useState } from "react";
import { Loader2, MessageSquare, RefreshCw, Send } from "lucide-react";
import { ConversationItem, MessageItem, api, getErrorMessage } from "@/lib/api";
import { useToast } from "@/components/ToastProvider";

interface MessagesPanelProps {
  currentUserId: string;
  initialConversationId?: string | null;
  emptyHint?: string;
}

export default function MessagesPanel({
  currentUserId,
  initialConversationId,
  emptyHint = "Start a conversation from any booking, enquiry, or studio profile.",
}: MessagesPanelProps) {
  const { notify } = useToast();

  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(initialConversationId || null);
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [draft, setDraft] = useState("");
  const [loadingList, setLoadingList] = useState(true);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [sending, setSending] = useState(false);

  const loadConversations = useCallback(async () => {
    setLoadingList(true);
    try {
      const res = await api.listConversations();
      const rows = Array.isArray(res.data) ? res.data : [];
      setConversations(rows);
      setSelectedId((prev) => {
        if (initialConversationId && rows.some((c) => c.id === initialConversationId)) {
          return initialConversationId;
        }
        if (prev && rows.some((c) => c.id === prev)) {
          return prev;
        }
        return rows[0]?.id ?? null;
      });
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Failed to load conversations."), "error");
    } finally {
      setLoadingList(false);
    }
  }, [initialConversationId, notify]);

  const loadThread = useCallback(
    async (convId: string) => {
      setLoadingMessages(true);
      try {
        const res = await api.getConversationMessages(convId, true);
        setMessages(Array.isArray(res.data) ? res.data : []);
        setConversations((prev) =>
          prev.map((c) => (c.id === convId ? { ...c, unread_count: 0 } : c))
        );
      } catch (err: unknown) {
        notify(getErrorMessage(err, "Unable to open conversation messages."), "error");
      } finally {
        setLoadingMessages(false);
      }
    },
    [notify]
  );

  useEffect(() => {
    loadConversations();
  }, [loadConversations]);

  useEffect(() => {
    if (initialConversationId) {
      setSelectedId(initialConversationId);
    }
  }, [initialConversationId]);

  useEffect(() => {
    if (selectedId) {
      loadThread(selectedId);
    } else {
      setMessages([]);
    }
  }, [selectedId, loadThread]);

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedId || !draft.trim()) return;
    setSending(true);
    try {
      const res = await api.postConversationMessage(selectedId, {
        message_type: "text",
        content: draft.trim(),
      });
      setMessages((prev) => [...prev, res.data]);
      setConversations((prev) =>
        prev.map((c) => (c.id === selectedId ? { ...c, last_message: res.data } : c))
      );
      setDraft("");
    } catch (err: unknown) {
      notify(getErrorMessage(err, "Message delivery failed."), "error");
    } finally {
      setSending(false);
    }
  };

  if (loadingList) {
    return (
      <div className="p-8 rounded-2xl bg-[#14151b] border border-white/10 text-xs text-gray-400 flex items-center gap-2">
        <Loader2 className="w-4 h-4 animate-spin text-[#FF5E1E]" /> Loading inbox...
      </div>
    );
  }

  if (conversations.length === 0) {
    return (
      <div className="p-10 rounded-2xl bg-[#14151b] border border-white/10 text-center space-y-2 text-xs">
        <MessageSquare className="w-6 h-6 text-[#FF5E1E] mx-auto" />
        <p className="font-bold text-white text-sm">No conversations yet</p>
        <p className="text-gray-400">{emptyHint}</p>
      </div>
    );
  }

  const activeConv = conversations.find((c) => c.id === selectedId) || null;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 text-xs">
      {/* Conversation List */}
      <div className="rounded-2xl bg-[#14151b] border border-white/10 p-4 space-y-3 max-h-[540px] overflow-y-auto">
        <div className="flex items-center justify-between pb-2 border-b border-white/10">
          <span className="font-bold text-white">Conversations ({conversations.length})</span>
          <button
            type="button"
            onClick={loadConversations}
            aria-label="Refresh conversations"
            className="text-gray-400 hover:text-white"
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
        </div>
        <div className="space-y-2">
          {conversations.map((conv) => {
            const others = conv.participants.filter((p) => p.user_id !== currentUserId);
            const displayNames =
              others.map((p) => p.full_name || p.participant_role).join(", ") || "Marketplace Thread";
            const contextTag = conv.booking_id
              ? `Booking #${conv.booking_id.slice(0, 8)}`
              : conv.enquiry_id
                ? `Enquiry #${conv.enquiry_id.slice(0, 8)}`
                : "Direct Inquiry";
            const isSelected = conv.id === selectedId;
            return (
              <button
                key={conv.id}
                type="button"
                onClick={() => setSelectedId(conv.id)}
                className={`w-full text-left p-3 rounded-xl border transition-colors space-y-1 ${
                  isSelected
                    ? "bg-[#C73D07]/20 border-[#FF5E1E]"
                    : "bg-[#1a1b24] border-white/5 hover:border-white/20"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-white truncate">{displayNames}</span>
                  {conv.unread_count > 0 && (
                    <span className="px-1.5 py-0.5 rounded-full bg-[#FF5E1E] text-white text-[10px] font-bold">
                      {conv.unread_count}
                    </span>
                  )}
                </div>
                <div className="text-[11px] text-[#FF5E1E]">{contextTag}</div>
                {conv.last_message && (
                  <p className="text-gray-400 truncate">{conv.last_message.content}</p>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* Active Thread */}
      <div className="lg:col-span-2 rounded-2xl bg-[#14151b] border border-white/10 p-5 flex flex-col h-[540px]">
        {!activeConv ? (
          <div className="m-auto text-gray-400">Select a conversation to view messages.</div>
        ) : (
          <>
            <div className="flex items-center justify-between pb-3 border-b border-white/10">
              <div>
                <div className="font-bold text-white text-sm">
                  {activeConv.participants
                    .filter((p) => p.user_id !== currentUserId)
                    .map((p) => p.full_name || p.participant_role)
                    .join(", ") || "Conversation"}
                </div>
                <div className="text-[11px] text-gray-400">
                  {activeConv.booking_id
                    ? `Booking ${activeConv.booking_id.slice(0, 8)}`
                    : activeConv.enquiry_id
                      ? `Enquiry ${activeConv.enquiry_id.slice(0, 8)}`
                      : "Participant-isolated thread (Postgres RLS enforced)"}
                </div>
              </div>
              <button
                type="button"
                onClick={() => loadThread(activeConv.id)}
                className="px-2.5 py-1 rounded-lg bg-white/10 hover:bg-white/15 text-gray-200 flex items-center gap-1"
              >
                <RefreshCw className="w-3 h-3" /> Sync
              </button>
            </div>

            <div className="flex-1 overflow-y-auto py-4 space-y-3">
              {loadingMessages ? (
                <div className="text-gray-400 flex items-center gap-2">
                  <Loader2 className="w-4 h-4 animate-spin text-[#FF5E1E]" /> Loading messages...
                </div>
              ) : messages.length === 0 ? (
                <div className="text-gray-400 text-center py-8">
                  No messages yet. Send the first message below.
                </div>
              ) : (
                messages.map((msg) => {
                  const mine = msg.sender_id === currentUserId;
                  return (
                    <div key={msg.id} className={`flex ${mine ? "justify-end" : "justify-start"}`}>
                      <div
                        className={`max-w-[78%] px-3.5 py-2.5 rounded-2xl space-y-1 ${
                          mine
                            ? "bg-[#C73D07] text-white"
                            : "bg-[#1a1b24] border border-white/10 text-gray-200"
                        }`}
                      >
                        <p className="whitespace-pre-wrap break-words">{msg.content}</p>
                        <div
                          className={`text-[10px] ${
                            mine ? "text-white/75" : "text-gray-400"
                          }`}
                        >
                          {new Date(msg.created_at).toLocaleString()}
                          {mine && msg.read_at ? " • Read" : ""}
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            <form onSubmit={handleSend} className="pt-3 border-t border-white/10 flex gap-2">
              <input
                type="text"
                required
                maxLength={4000}
                placeholder="Write a message..."
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                className="flex-1 bg-[#1b1c23] border border-white/15 rounded-xl px-3.5 py-2.5 text-white placeholder-gray-500 focus:outline-none focus:border-[#FF5E1E]"
              />
              <button
                type="submit"
                disabled={sending || !draft.trim()}
                className="px-4 py-2.5 rounded-xl bg-[#C73D07] hover:bg-[#B83606] disabled:opacity-50 text-white font-semibold flex items-center gap-1.5"
              >
                <Send className="w-3.5 h-3.5" /> Send
              </button>
            </form>
          </>
        )}
      </div>
    </div>
  );
}
