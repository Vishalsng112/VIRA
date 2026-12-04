export interface Principal { user_id: number; username: string; roles: string[]; public_id?: string; }
export interface Conversation {
  id: string; conversation_id?: string; title: string; created_at: string; updated_at: string;
  active_branch_id?: string; active_head_message_id?: string;
}
export interface Message {
  id: string; role: string; content: string; created_at: string; run_id?: string;
  conversation_id?: string; parent_message_id?: string; branch_id?: string;
  revision?: number; status?: string; edited_at?: string;
}
export interface AgentSummary { id: string; name: string; description: string; default: boolean; profile?: string; }
export interface TraceEvent { type: string; [key: string]: any; }
export interface ApprovalProposal {
  tool?: string;
  capability?: string;
  capabilities?: string[];
  action?: string;
  resource_kind?: string;
  environment?: string;
  exact?: string;
  folder?: string;
}
export interface ApprovalContext {
  organization_id?: string | null;
  conversation_id?: string | null;
  run_id?: string | null;
  parent_run_id?: string | null;
  project_id?: string | null;
  workspace_id?: string | null;
  sandbox_id?: string | null;
  agent_id?: string | null;
  agent_role?: string | null;
  delegation_chain?: string[] | null;
}
export interface PendingApproval {
  id: string;
  run_id?: string | null;
  tool_name: string;
  action: string;
  reason: string;
  arguments: Record<string, any>;
  proposal?: ApprovalProposal | null;
  context?: ApprovalContext | null;
  expires_at?: string | null;
  status?: string;
  grant_id?: string | null;
}
export interface PermissionGrant {
  id: string;
  principal_id: number;
  organization_id?: string | null;
  agent_scope: string;
  capability: string;
  action: string;
  resource_kind: string;
  resource_pattern: string;
  environment: string;
  temporal_scope: string;
  scope_id?: string | null;
  constraints?: Record<string, any>;
  source_approval_id?: string | null;
  created_at: string;
  expires_at?: string | null;
  max_uses?: number | null;
  used_count: number;
  delegate?: number;
  revoked_at?: string | null;
}
export interface NavItem { id: string; label: string; path: string; icon: string; admin?: boolean; }
