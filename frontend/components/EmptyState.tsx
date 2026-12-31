import Link from "next/link";
import type { ReactNode } from "react";

interface EmptyStateProps {
  title: string;
  description?: string;
  icon?: ReactNode;
  action?: { label: string; href?: string; onClick?: () => void };
}

const ACTION_CLASS =
  "inline-block px-4 py-2 rounded-xl bg-[#C73D07] hover:bg-[#B83606] text-white text-xs font-semibold transition-colors";

/** One look for "nothing here yet": says what is missing and offers the next step. */
export function EmptyState({ title, description, icon, action }: EmptyStateProps) {
  return (
    <div className="p-10 rounded-2xl bg-[#14151b] border border-white/10 text-center space-y-3">
      {icon && <div className="flex justify-center text-gray-400">{icon}</div>}
      <h2 className="text-sm font-bold text-white">{title}</h2>
      {description && <p className="text-xs text-gray-400 max-w-md mx-auto">{description}</p>}
      {action &&
        (action.href ? (
          <Link href={action.href} className={ACTION_CLASS}>
            {action.label}
          </Link>
        ) : (
          <button type="button" onClick={action.onClick} className={ACTION_CLASS}>
            {action.label}
          </button>
        ))}
    </div>
  );
}
