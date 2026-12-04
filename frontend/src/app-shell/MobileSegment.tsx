export function MobileSegment<T extends string>({ name, options, value, onChange }: {
  name: string;
  options: readonly [{ id: T; label: string }, { id: T; label: string }];
  value: T;
  onChange: (value: T) => void;
}) {
  return <div className="mobile-segment" role="group" aria-label={name} data-second={value === options[1].id}>
    {options.map(option => <button key={option.id} type="button" aria-pressed={option.id === value}
      onClick={() => onChange(option.id)}>{option.label}</button>)}
  </div>;
}
