// Spreadsheet exports contain untrusted record names, codes and descriptions.
export function csvCell(value:string|number|null|undefined):string {
  let text=String(value??"");
  // Detect operators even after BOM, whitespace, invisible format characters
  // or control characters, and their compatibility/full-width equivalents.
  // Keep original text; normalize only for detection. Quoting alone is not
  // sufficient to prevent formula interpretation in spreadsheet software.
  const normalized=text.normalize("NFKC");
  const candidate=normalized.replace(/^[\s\p{Cc}\p{Cf}]+/u,"");
  if (/^[=+@-]/u.test(candidate)||/^[\t\r\n\p{Cc}\p{Cf}]/u.test(normalized))
    text="'"+text;
  return '"'+text.replaceAll('"','""')+'"';
}

export function csvRows(rows:readonly (readonly (string|number|null|undefined)[])[]):string {
  return rows.map(row=>row.map(csvCell).join(",")).join("\r\n");
}
