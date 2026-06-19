/**
 * StageProgress
 * Renders a horizontal stepper reflecting the current interview stage.
 * Stage state comes from the parent via the `stage` prop (string matching Stage enum names).
 */

const STAGES = [
  {
    key: "INTRO",
    label: "Self-Introduction",
    hint: "Tell Alex about yourself",
    icon: "👋",
  },
  {
    key: "EXPERIENCE",
    label: "Past Experience",
    hint: "Walk through your work history",
    icon: "💼",
  },
  {
    key: "DONE",
    label: "Complete",
    hint: "Interview finished",
    icon: "✅",
  },
];

export default function StageProgress({ stage }) {
  const currentIdx = STAGES.findIndex((s) => s.key === stage);

  return (
    <div className="stage-progress">
      {STAGES.map((s, i) => {
        const isDone = i < currentIdx;
        const isCurrent = i === currentIdx;
        return (
          <div
            key={s.key}
            className={`stage-step ${isDone ? "done" : ""} ${isCurrent ? "current" : ""}`}
          >
            <div className="step-connector-left" />
            <div className="step-dot">
              {isDone ? "✓" : isCurrent ? s.icon : i + 1}
            </div>
            <div className="step-connector-right" />
            <div className="step-meta">
              <div className="step-label">{s.label}</div>
              {isCurrent && <div className="step-hint">{s.hint}</div>}
            </div>
          </div>
        );
      })}
    </div>
  );
}
