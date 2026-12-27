import React, { useEffect, useId, useRef, useState } from "react";
import { Icon } from "./icons";

export interface Option { value: string; label: string; /** Motif affiché : l'option est alors désactivée. */ unavailable?: string; /** Précision, à côté du nom. */ note?: string }
/** Menu court. Une option indisponible reste visible, désactivée, avec son motif. */
export const Choice: React.FC<{
  name: string; value: string; options: Option[]; onChange: (value: string) => void; className?: string; children?: React.ReactNode;
}> = ({ name, value, options, onChange, className = "", children }) => {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    const outside = (event: Event) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  const current = options.find(option => option.value === value)?.label ?? value;
  const close = () => { setOpen(false); button.current?.focus(); };
  return <div className={`mk-choice ${className}`} ref={root} onKeyDown={event => { if (event.key === "Escape" && open) { event.stopPropagation(); close(); } }}>
    <button ref={button} type="button" className="mk-choice-button" aria-expanded={open} aria-controls={id} aria-label={`${name} : ${current}`}
      onClick={() => setOpen(!open)}>{children ?? current}<Icon name="down" size={14} stroke={2.6} /></button>
    {open && <ul className="mk-choice-list" id={id} aria-label={name}>
      {options.map(option => <li key={option.value}>
        <button type="button" className="mk-option" aria-pressed={option.value === value} disabled={!!option.unavailable}
          onClick={() => { onChange(option.value); close(); }}>
          <span>{option.label}</span>{(option.unavailable ?? option.note) && <small>{option.unavailable ?? option.note}</small>}
        </button></li>)}
    </ul>}
  </div>;
};
