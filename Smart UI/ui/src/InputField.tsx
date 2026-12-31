import { useId } from "react";
import type { InputBlock } from "./app-view";
import { display, type Value } from "./formulas";
import { useSmartAppState } from "./useSmartApp";

// Any other type becomes plain text, so an app that skipped the tool's checks can't show a password box.
const HTML_INPUT_TYPES: Partial<Record<InputBlock["input_type"], string>> = {
  number: "number",
  slider: "range",
  email: "email",
  phone: "tel",
  date: "date",
  time: "time",
};
const DEFAULT_STARS = 5;

type ControlProps = { field: InputBlock; id: string; value: Value; onChange: (value: Value) => void };

export function InputField({ field }: { field: InputBlock }) {
  const { values, setValue } = useSmartAppState();
  const id = useId();
  const control: ControlProps = { field, id, value: values[field.id], onChange: (value) => setValue(field.id, value) };

  switch (field.input_type) {
    case "switch":
      return <Switch {...control} />;
    case "choice":
    case "multi_choice":
      return <Group field={field}><Options {...control} /></Group>;
    case "rating":
      return <Group field={field}><Stars {...control} /></Group>;
  }
  return (
    <div className="field">
      <label htmlFor={id}>
        <Caption field={field} />
        {field.input_type === "slider" && <output htmlFor={id}>{display(control.value)}</output>}
      </label>
      <SingleControl {...control} />
    </div>
  );
}

function SingleControl({ field, id, value, onChange }: ControlProps) {
  const shared = { id, required: field.required, value: String(value) };
  if (field.input_type === "long_text") {
    return <textarea {...shared} rows={3} placeholder={field.placeholder ?? undefined} onChange={(event) => onChange(event.target.value)} />;
  }
  if (field.input_type === "dropdown") {
    return (
      <select {...shared} onChange={(event) => onChange(event.target.value)}>
        <option value="">{field.placeholder ?? "Choose one"}</option>
        {field.options.map((option) => <option key={option}>{option}</option>)}
      </select>
    );
  }
  const isSlider = field.input_type === "slider";
  const isNumber = isSlider || field.input_type === "number";
  return (
    <input
      {...shared}
      type={HTML_INPUT_TYPES[field.input_type] ?? "text"}
      placeholder={field.placeholder ?? undefined}
      min={field.min_value ?? undefined}
      max={field.max_value ?? undefined}
      step={isNumber ? (field.step ?? (isSlider ? 1 : "any")) : undefined}
      onChange={({ target }) => onChange(isNumber && target.value !== "" ? target.valueAsNumber : target.value)}
    />
  );
}

function Switch({ field, id, value, onChange }: ControlProps) {
  return (
    <label className="switch" htmlFor={id}>
      <input id={id} type="checkbox" role="switch" checked={value === true} onChange={(event) => onChange(event.target.checked)} />
      <span>{field.label}</span>
    </label>
  );
}

function Options({ field, id, value, onChange }: ControlProps) {
  const isMulti = field.input_type === "multi_choice";
  const chosen = Array.isArray(value) ? value : [value];
  const pick = (option: string) => {
    if (!isMulti) return onChange(option);
    onChange(field.options.filter((other) => (other === option ? !chosen.includes(option) : chosen.includes(other))));
  };
  return (
    <div className="options">
      {field.options.map((option) => (
        <label key={option} className="option">
          <input
            type={isMulti ? "checkbox" : "radio"}
            name={id}
            required={field.required && !isMulti}
            checked={chosen.includes(option)}
            onChange={() => pick(option)}
          />
          <span>{option}</span>
        </label>
      ))}
    </div>
  );
}

function Stars({ field, id, value, onChange }: ControlProps) {
  const stars = Array.from({ length: field.max_value ?? DEFAULT_STARS }, (_, index) => index + 1);
  return (
    <div className="stars">
      {stars.map((star) => (
        <label key={star} className={star <= Number(value) ? "star filled" : "star"}>
          <input type="radio" name={id} required={field.required} checked={star === value} onChange={() => onChange(star)} />
          <span className="hidden-text">{star} of {stars.length}</span>
          <span aria-hidden="true">★</span>
        </label>
      ))}
    </div>
  );
}

function Group({ field, children }: { field: InputBlock; children: React.ReactNode }) {
  return (
    <fieldset className="field">
      <legend><Caption field={field} /></legend>
      {children}
    </fieldset>
  );
}

function Caption({ field }: { field: InputBlock }) {
  return (
    <span>
      {field.label}
      {!field.required && <span className="optional"> (optional)</span>}
    </span>
  );
}
