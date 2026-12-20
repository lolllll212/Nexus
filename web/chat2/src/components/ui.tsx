import { cn } from '../utils/cn';

export function Switch({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: () => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={onChange}
      className={cn(
        "relative h-[17px] w-[30px] shrink-0 rounded-full border transition-colors disabled:opacity-40",
        checked
          ? "border-[#d6582e] bg-[#e9663c]"
          : "border-[#d9d2c4] bg-[#e9e3d8] hover:bg-[#e2dbcf]",
      )}
    >
      <span
        className={cn(
          "absolute top-1/2 h-[11px] w-[11px] -translate-y-1/2 rounded-full bg-white shadow-sm transition-all",
          checked ? "left-[16px]" : "left-[2px]",
        )}
      />
    </button>
  );
}
