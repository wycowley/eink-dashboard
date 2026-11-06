/** Mirrors backend/app/models/tool.py. */
export type ToolKind = 'builtin' | 'http' | 'mcp' | 'code';

export interface JsonSchemaProperty {
  type?: string;
  description?: string;
  default?: unknown;
  enum?: unknown[];
}

export interface JsonSchema {
  type?: string;
  properties?: Record<string, JsonSchemaProperty>;
  required?: string[];
}

export interface Tool {
  id: string;
  name: string;
  description: string;
  kind: ToolKind;
  namespace_id: string;
  input_schema: JsonSchema;
  output_schema: JsonSchema;
  /** Names of the secrets it needs, loaded from its connection at run time. */
  secrets: string[];
  connection_id: string | null;
  config: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}
