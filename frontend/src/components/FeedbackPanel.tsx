interface FeedbackPanelProps {
  title: string;
  message: string;
  actionLabel?: string;
  onAction?: () => void;
}

export function FeedbackPanel({ title, message, actionLabel, onAction }: FeedbackPanelProps) {
  return (
    <div className="feedback-panel" role={actionLabel ? "alert" : "status"}>
      <span className="feedback-panel__ornament" aria-hidden="true">
        ✳
      </span>
      <h2>{title}</h2>
      <p>{message}</p>
      {actionLabel && onAction ? (
        <button className="text-action" onClick={onAction} type="button">
          {actionLabel}
        </button>
      ) : null}
    </div>
  );
}
