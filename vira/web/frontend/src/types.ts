export interface Principal { user_id: number; username: string; roles: string[]; public_id?: string; }
export interface Conversation { id: string; title: string; created_at: string; updated_at: string; }
export interface Message { id: string; role: string; content: string; created_at: string; run_id?: string; }
export interface AgentSummary { id: string; name: string; description: string; default: boolean; profile?: string; }
export interface TraceEvent { type: string; [key: string]: any; }
export interface NavItem { id: string; label: string; path: string; icon: string; admin?: boolean; }
