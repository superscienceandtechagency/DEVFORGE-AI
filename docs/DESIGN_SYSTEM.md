# DEVFORGE UI Design System

## Direction

DEVFORGE uses a restrained dark engineering-tool aesthetic: precise typography, compact data density, visible runtime state, and neutral surfaces. The interface is optimized for scanning task, patch, verification, and repository information rather than marketing conversion.

## Color tokens

| Token | Purpose |
|---|---|
| `--bg` | Application canvas |
| `--surface` | Cards, panels, tables, and standard surfaces |
| `--surface-raised` | Hovered or elevated controls |
| `--border` | Standard separators and control boundaries |
| `--border-strong` | Stronger interactive boundaries |
| `--text` | Primary content |
| `--muted` | Secondary labels and metadata |
| `--accent` | Primary actions and active state |
| `--success` | Available, approved, and passed states |
| `--warning` | Pending or unavailable runtime states |
| `--danger` | Failed or rejected states |
| `--info` | Running or informational states |

Raw component hex values should not be introduced. Use semantic tokens and existing status-pill classes.

## Typography

- UI font: Inter when available, otherwise the platform system sans-serif stack
- Technical values and IDs: `DM Mono` when available, otherwise the platform monospace stack
- Page titles use a compact display scale
- Body text remains at 12-14px for dense local application readability
- Metadata uses uppercase tracking where it provides hierarchy, not decoration

## Spacing and shape

- Small radius: 6px
- Panel radius: 10px
- Large surfaces: 14px
- Default control height: 40px
- Touch targets use at least 40px; 44px is preferred on small screens
- Panel shadows are restrained and used for elevation, not every container

## Components

- Primary button: approval, submission, and positive creation
- Secondary button: review, close, navigation, and retry
- Status pill: concise, text-labeled state
- Runtime banner: unavailable or consequential-state notice
- Metric card: actual persisted counts only
- Table: contained horizontal scrolling with a full-width wrapper
- Empty state: explain why there is no data and offer the next real action
- Artifact preview: text-only rendering, never executable HTML
- Verification card: status, command, exit code, output, and provenance

## Motion

- Fast UI feedback: 150ms
- Standard surface transitions: 220ms
- No width/height animation
- `prefers-reduced-motion` must disable or reduce non-essential motion

## Responsive behavior

- Desktop: fixed sidebar and wide content canvas
- Tablet: narrower sidebar and stacked detail layouts
- Mobile: horizontal navigation rail and single-column content
- Tables: remain contained with horizontal scrolling
- Forms: controls stack below 680px
- Dialogs: none are currently implemented

## Accessibility

- Maintain visible keyboard focus for all interactive controls
- Do not remove focus outlines without an equivalent ring
- Labels remain associated with inputs
- Status and error text use semantic live or alert regions
- Critical and serious axe violations must remain at zero
- Content must retain contrast and remain usable at 360px width
