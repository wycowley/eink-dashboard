/** A running agent turn waiting on a card in the chat. Mirrors backend/app/models/user_request.py. */

/** What the model gets back. */
export type RequestResult = 'saved' | 'approved' | 'declined' | 'cancelled' | 'timed_out';

/** The user types a secret. */
export interface SecretRequest {
  kind: 'secret';
  id: string;
  connection_id: string;
  service: string;
  secret_name: string;
  hosts: string[];
  instructions: string;
  signup_url: string | null;
  /** Already stored: the user may only approve the hosts. */
  has_value: boolean;
  /** The stored secret was rejected; a new one is needed. */
  replacing: boolean;
}

/** The user approves or declines something before it happens. */
export interface ApprovalRequest {
  kind: 'approval';
  id: string;
  title: string;
  summary: string;
  /** `previous`: what it was when last approved, if that differs. */
  details: { label: string; value: string; previous: string | null }[];
  warning: string | null;
  approve_label: string;
  /** Code to review. */
  review: Review | null;
}

/** Mirrors backend/app/models/approval.py. */
export interface CodeLine {
  kind: 'same' | 'added' | 'removed';
  text: string;
}

export interface ToolTest {
  ok: boolean;
  inputs: string;
  output: string;
  logs: string;
  requests: { method: string; url: string; status: number | null; error: string | null }[];
}

export interface ToolReview {
  kind: 'tool';
  tool_id: string;
  lines: CodeLine[];
  is_edit: boolean;
  /** A test of exactly this code. */
  test: ToolTest | null;
}

/** Code that isn't what's being approved: a test, a single run, or an automation's tool. */
export interface CodeOnlyReview {
  kind: 'automation' | 'code';
  lines: CodeLine[];
}

export type Review = ToolReview | CodeOnlyReview;

/** The user signs in on the provider's own site; the relay brings them back. */
export interface SignInRequest {
  kind: 'sign_in';
  /** The sign-in's OAuth state. */
  id: string;
  service: string;
  url: string;
}

export type UserRequest = SecretRequest | ApprovalRequest | SignInRequest;
