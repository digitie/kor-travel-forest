"use client";

import { useEffect } from "react";
import { useFilterCombobox, type FilterComboboxOptions } from "@kor-travel/ui/filter-combobox";
import { Popover, PopoverAnchor, PopoverContent } from "@kor-travel/ui/popover";
import { Button } from "@kor-travel/ui/button";
import { Input } from "@kor-travel/ui/input";
import { Check, X } from "lucide-react";

type Props = Omit<FilterComboboxOptions, "maxSelected"> & {
  placeholder: string;
  compact?: boolean;
};

/** 지도 필터는 최대 10개, 역 검색은 한 곳만 선택한다. */
export function FilterCombobox({ compact = false, placeholder, ...props }: Props) {
  const { id, value, mode = "multiple", disabled } = props;
  const box = useFilterCombobox({ ...props, maxSelected: 10 });
  const { anchor, label, selected, filtered, active, popover } = box;
  const { open, onOpenChange } = popover;

  useEffect(() => {
    const node = anchor.current;
    if (!open || !node) return;
    const observer = new ResizeObserver(() => {
      if (!node.getClientRects().length) onOpenChange(false);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [open, anchor, onOpenChange]);

  return <Popover {...popover}>
    <PopoverAnchor asChild><div ref={anchor} data-slot="combobox-chips" className={`flex min-w-0 items-center gap-1 rounded-md border ${compact ? "kt-map-combobox" : "flex-wrap p-1"}`}>
      <div className="kt-map-selected-chips">{mode === "multiple" ? value.map((item) => <span key={item} data-slot="combobox-chip" className="inline-flex items-center gap-1 rounded-sm bg-secondary pl-1 text-secondary-foreground">
        <span className="min-w-0 truncate" title={label(item)}>{label(item)}</span>
        <Button variant="ghost" size="icon-xs" data-slot="combobox-chip-remove" aria-label={`${label(item)} 선택 해제`}
          type="button" disabled={disabled} onClick={() => box.remove(item)}><X aria-hidden="true" /></Button>
      </span>) : null}</div>
      <Input {...box.inputProps} id={id} data-slot="combobox-chip-input"
        className="min-w-0 flex-1 border-0 bg-transparent shadow-none" autoComplete="off"
        placeholder={mode === "multiple" && value.length ? "추가 선택" : placeholder} />
      {mode === "single" && value[0] !== undefined ? (
        <Button variant="ghost" size="icon-xs" type="button" disabled={disabled}
          aria-label={label(value[0]) + " 선택 해제"} onClick={() => box.remove(value[0]!)}>
          <X aria-hidden="true" />
        </Button>
      ) : null}
    </div></PopoverAnchor>
    <PopoverContent {...box.content} data-slot="combobox-content" align="start"
      className="max-h-[min(16rem,var(--radix-popover-content-available-height))] w-(--radix-popover-trigger-width) min-w-48 max-w-[calc(100vw-2rem)] overflow-y-auto">
      <div id={box.listId} role="listbox" aria-multiselectable={mode === "multiple" || undefined} aria-label={placeholder}>
        {filtered.map((option, index) => <button key={option.value} id={box.optionId(index)} type="button" role="option"
          aria-selected={selected.has(option.value)} disabled={box.unavailable(option.value)}
          className={`flex min-h-11 w-full items-center gap-2 rounded-sm px-2 text-left whitespace-normal break-words disabled:opacity-50 ${active === index ? "bg-accent" : ""}`}
          onMouseDown={(event) => event.preventDefault()} onMouseMove={() => box.setActive(index)} onClick={() => box.choose(option.value)}>
          <Check aria-hidden="true" size={14} className={`shrink-0 ${selected.has(option.value) ? "" : "invisible"}`} />
          {/* 글자 노드는 flex 항목이라 min-width:auto(공백 없는 긴 이름의 최소 내용 폭)로 넘친다. span으로 감싸 줄바꿈한다. */}
          <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{option.label}</span>
        </button>)}
      </div>
      {/* 빈 결과를 화면 낭독기에 알린다. live region은 내용보다 먼저 있어야 바뀐 내용을 읽으므로 늘 그려 두고 글만 바꾼다. */}
      <p data-slot="combobox-empty" role="status" aria-live="polite">{filtered.length ? "" : "검색 결과가 없습니다."}</p>
    </PopoverContent>
  </Popover>;
}
