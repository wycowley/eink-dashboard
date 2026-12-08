import { Component, computed, inject, signal } from '@angular/core';
import { JsonSchemaProperty, Tool, ToolKind, providedSecrets } from '../../../core/models';
import { humanize } from '../../../shared/relative-time';
import { ToolsStore } from './tools-store';

/** Groups with more tools than this start collapsed. */
const COLLAPSE_OVER = 5;

const KIND_TEXT: Record<ToolKind, string> = {
  builtin: 'Built in',
  mcp: 'Connected app',
  code: 'Custom code',
};

interface Field {
  name: string;
  label: string;
  hint: string;
  required: boolean;
  control: 'text' | 'number' | 'checkbox' | 'select' | 'json';
  options: string[];
  value: string;
  checked: boolean;
}

function fieldOf(name: string, prop: JsonSchemaProperty, required: boolean): Field {
  const control: Field['control'] = prop.enum?.length
    ? 'select'
    : prop.type === 'boolean'
      ? 'checkbox'
      : prop.type === 'number' || prop.type === 'integer'
        ? 'number'
        : prop.type === 'object' || prop.type === 'array'
          ? 'json'
          : 'text';
  const initial = prop.default ?? '';
  return {
    name,
    label: humanize(name),
    hint: prop.description ?? '',
    required,
    control,
    options: (prop.enum ?? []).map(String),
    value: typeof initial === 'string' ? initial : JSON.stringify(initial),
    checked: prop.default === true,
  };
}

/** Reads the form back into tool inputs, typed by the schema. Blank optional fields are left out. */
function readInputs(form: HTMLFormElement, fields: Field[]): Record<string, unknown> {
  const inputs: Record<string, unknown> = {};
  for (const field of fields) {
    const el = form.elements.namedItem(field.name) as HTMLInputElement | null;
    if (!el) continue;
    if (field.control === 'checkbox') {
      inputs[field.name] = el.checked;
      continue;
    }
    const raw = el.value.trim();
    if (!raw && !field.required) continue;
    if (field.control === 'number') inputs[field.name] = Number(raw);
    else if (field.control === 'json') {
      try {
        inputs[field.name] = JSON.parse(raw);
      } catch {
        inputs[field.name] = raw;
      }
    } else inputs[field.name] = raw;
  }
  return inputs;
}

/** The toolkit automations and the agent use, grouped by service. Each can be tried here. */
@Component({
  selector: 'app-tools-panel',
  providers: [ToolsStore],
  templateUrl: './tools-panel.html',
  styleUrls: ['../panel.css', './tools-panel.css'],
})
export class ToolsPanel {
  protected readonly store = inject(ToolsStore);

  protected readonly open = signal<string | null>(null);
  /** The tool whose delete button is asking for a second click. */
  protected readonly confirming = signal<string | null>(null);
  /** Groups the user opened or closed; the rest follow COLLAPSE_OVER. */
  private readonly expanded = signal<Record<string, boolean>>({});

  protected readonly groups = computed(() => {
    const tools = this.store.tools();
    if (!tools) return null;
    const connections = new Map(this.store.connections().map((c) => [c.id, c]));
    const results = this.store.results();
    const removeErrors = this.store.removeErrors();
    const rows = tools.map((tool) => {
      const connection = tool.connection_id ? connections.get(tool.connection_id) : undefined;
      const provided = connection ? providedSecrets(connection) : [];
      const missing = tool.secrets.filter((s) => !provided.includes(s));
      const required = new Set(tool.input_schema.required ?? []);
      const result = results[tool.id];
      return {
        tool,
        label: humanize(tool.name),
        kind: KIND_TEXT[tool.kind],
        needs: missing.length ? 'Needs a key in Connections' : '',
        fields: Object.entries(tool.input_schema.properties ?? {}).map(([name, prop]) =>
          fieldOf(name, prop, required.has(name)),
        ),
        open: this.open() === tool.id,
        deletable: tool.kind === 'code',
        confirming: this.confirming() === tool.id,
        removeError: removeErrors[tool.id] ?? null,
        trying: this.store.trying() === tool.id,
        output: result?.ok ? JSON.stringify(result.output, null, 2) : null,
        error: result && !result.ok ? result.error : null,
      };
    });
    const byNamespace = new Map<string, typeof rows>();
    for (const row of rows) {
      byNamespace.set(row.tool.namespace_id, [
        ...(byNamespace.get(row.tool.namespace_id) ?? []),
        row,
      ]);
    }
    return [...byNamespace.entries()]
      .map(([id, rows]) => {
        const ns = this.store.namespaces().find((n) => n.id === id);
        const expanded = this.expanded()[id] ?? rows.length <= COLLAPSE_OVER;
        return { id, name: ns ? humanize(ns.name) : 'Other', count: rows.length, expanded, rows };
      })
      .sort((a, b) => a.name.localeCompare(b.name));
  });

  protected toggle(id: string): void {
    this.open.set(this.open() === id ? null : id);
  }

  protected toggleGroup(id: string, expanded: boolean): void {
    this.expanded.update((all) => ({ ...all, [id]: !expanded }));
  }

  protected submit(event: Event, tool: Tool, fields: Field[]): void {
    event.preventDefault();
    this.store.try(tool, readInputs(event.target as HTMLFormElement, fields));
  }
}
