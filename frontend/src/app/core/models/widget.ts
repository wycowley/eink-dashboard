/** Mirrors backend/app/models/widget.py. */
export interface Widget {
  id: string;
  name: string;
  description: string;
  /** Jinja2 HTML rendered with `state`, `width`, `height` and `now`. */
  template: string;
  /** Size when first dropped onto a screen. */
  default_w: number;
  default_h: number;
  created_at: string;
  updated_at: string;
}
