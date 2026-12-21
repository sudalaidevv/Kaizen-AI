import { useState } from "react";
import {
  Bot,
  ChevronLeft,
  ChevronRight,
  FolderKanban,
  MessageSquare,
  MemoryStick,
  Plus,
  Search,
  Settings,
  ShieldCheck,
  Pin,
  PinOff,
  ArchiveRestore,
  Archive,
  X,
} from "lucide-react";

function isToday(value) {
  if (!value) return true;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return true;
  const today = new Date();
  return date.toDateString() === today.toDateString();
}

function isYesterday(value) {
  if (!value) return false;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return false;
  const yesterday = new Date();
  yesterday.setDate(yesterday.getDate() - 1);
  return date.toDateString() === yesterday.toDateString();
}

function Sidebar({
  open,
  setOpen,
  collapsed: controlledCollapsed,
  onCollapsedChange,
  onNewChat,
  conversations,
  activeConversationId,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  onOpenPanel,
  pinnedIds = [],
  archivedIds = [],
  onTogglePin,
  onToggleArchive,
  onClearAll,
  onLogout,
  user,
}) {
  const [conversationSearch, setConversationSearch] = useState("");
  const [internalCollapsed, setInternalCollapsed] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const collapsed = typeof controlledCollapsed === "boolean" ? controlledCollapsed : internalCollapsed;
  const toggleCollapsed = () => {
    const next = !collapsed;
    if (onCollapsedChange) onCollapsedChange(next);
    else setInternalCollapsed(next);
  };
  const filteredConversations = conversations.filter((conversation) =>
    conversation.title?.toLowerCase().includes(conversationSearch.toLowerCase().trim())
  );

  return (
    <aside className={`sidebar ${open ? "show" : ""} ${collapsed ? "collapsed" : ""}`}>
      <div className="sidebar-header">
        <button className="brand" onClick={onNewChat} aria-label="Open new chat">
          <span className="brand-mark brand-mini-mark"><span /></span>
          <span className="brand-name">KAIZEN <b>AI</b></span>
        </button>
        <button className="collapse-sidebar desktop-only" onClick={toggleCollapsed} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
          {collapsed ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}
        </button>
        <button className="close-sidebar mobile-only" onClick={() => setOpen(false)} aria-label="Close navigation"><X size={18} /></button>
      </div>

      <button className="new-chat" onClick={onNewChat} data-tooltip="New chat">
        <Plus size={16} />
        <span>New chat</span>
      </button>

      <div className="sidebar-section">
        <p className="sidebar-label">WORKSPACE</p>
        <button className="sidebar-item active" onClick={onNewChat} data-tooltip="Chat">
          <MessageSquare size={16} /><span>Chat</span>
        </button>
        <button className="sidebar-item" onClick={() => onOpenPanel("settings")} data-tooltip="AI models">
          <Bot size={16} /><span>AI models</span>
        </button>
        <button className="sidebar-item" onClick={() => onOpenPanel("rag")} data-tooltip="Projects">
          <FolderKanban size={16} /><span>Projects</span>
        </button>
        <button className="sidebar-item" onClick={() => onOpenPanel("memory")} data-tooltip="Memory">
          <MemoryStick size={16} /><span>Memory</span>
        </button>
      </div>

      <div className="history-section">
        <div className="history-heading">
          <p className="sidebar-label">CHATS</p>
          {conversations.length > 0 && <button type="button" onClick={onClearAll} aria-label="Clear all conversations">Clear</button>}
        </div>
        <label className="conversation-search">
          <Search size={13} />
          <input value={conversationSearch} onChange={(event) => setConversationSearch(event.target.value)} placeholder="Search" aria-label="Search conversations" />
        </label>
        <div className="conversation-list">
          {[
            ["Pinned", filteredConversations.filter((item) => pinnedIds.includes(item.id))],
            ["Today", filteredConversations.filter((item) => !pinnedIds.includes(item.id) && !archivedIds.includes(item.id) && isToday(item.updated_at || item.created_at))],
            ["Yesterday", filteredConversations.filter((item) => !pinnedIds.includes(item.id) && !archivedIds.includes(item.id) && isYesterday(item.updated_at || item.created_at))],
            ["Previous", filteredConversations.filter((item) => !pinnedIds.includes(item.id) && !archivedIds.includes(item.id) && !isToday(item.updated_at || item.created_at) && !isYesterday(item.updated_at || item.created_at))],
            ["Archived", filteredConversations.filter((item) => archivedIds.includes(item.id))],
          ].map(([label, items]) => items.length > 0 && (
            <div className="conversation-group" key={label}>
              <p>{label}</p>
              {items.map((conversation) => (
                <div
                  className={`conversation-row ${activeConversationId === conversation.id ? "active" : ""}`}
                  key={conversation.id}
                  role="button"
                  tabIndex={0}
                  onClick={() => onSelectConversation(conversation.id)}
                  onKeyDown={(event) => { if (event.key === "Enter") onSelectConversation(conversation.id); }}
                  title={conversation.title}
                >
                  <span className="conversation-title">{conversation.title}</span>
                  <span className="conversation-actions">
                    <button type="button" aria-label={pinnedIds.includes(conversation.id) ? "Unpin conversation" : "Pin conversation"} onClick={(event) => { event.stopPropagation(); onTogglePin(conversation.id); }}>
                      {pinnedIds.includes(conversation.id) ? <PinOff size={12} /> : <Pin size={12} />}
                    </button>
                    <button type="button" aria-label={archivedIds.includes(conversation.id) ? "Restore conversation" : "Archive conversation"} onClick={(event) => { event.stopPropagation(); onToggleArchive(conversation.id); }}>
                      {archivedIds.includes(conversation.id) ? <ArchiveRestore size={12} /> : <Archive size={12} />}
                    </button>
                    <button type="button" aria-label="Rename conversation" onClick={(event) => { event.stopPropagation(); onRenameConversation(conversation); }}>Rename</button>
                    <button type="button" aria-label="Delete conversation" onClick={(event) => { event.stopPropagation(); onDeleteConversation(conversation); }}>Delete</button>
                  </span>
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>

      <div className="sidebar-bottom">
        <button className="sidebar-item" onClick={() => onOpenPanel("actions")} data-tooltip="Actions">
          <ShieldCheck size={16} /><span>Actions</span>
        </button>
        <button className="sidebar-item" onClick={() => onOpenPanel("settings")} data-tooltip="Settings">
          <Settings size={16} /><span>Settings</span>
        </button>
        <button className="profile" onClick={() => setProfileOpen((value) => !value)} aria-expanded={profileOpen}>
          <span className="avatar">{(user?.name || "K").slice(0, 1).toUpperCase()}</span>
          <span className="profile-copy"><strong>{user?.name || "KAIZEN"}</strong><small>{user?.email || "Personal"}</small></span>
        </button>
        {profileOpen && (
          <div className="profile-menu">
            <button onClick={() => { setProfileOpen(false); onOpenPanel("profile"); }}>Profile information</button>
            <button onClick={() => { setProfileOpen(false); onOpenPanel("settings"); }}>Preferences</button>
            <button onClick={() => { setProfileOpen(false); onLogout(); }}>Log out</button>
          </div>
        )}
      </div>
    </aside>
  );
}

export default Sidebar;
