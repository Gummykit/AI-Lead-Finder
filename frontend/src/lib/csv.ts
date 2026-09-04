/**
 * Minimal CSV generation + browser download, no dependency. Escapes per
 * RFC 4180: a field containing a comma, quote, or newline is wrapped in
 * double quotes, with internal quotes doubled.
 */
function escapeCsvField(value: string | number | null | undefined): string {
  if (value == null) return "";
  const str = String(value);
  if (/[",\n\r]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

export function toCsv(headers: string[], rows: (string | number | null | undefined)[][]): string {
  const lines = [headers.map(escapeCsvField).join(",")];
  for (const row of rows) {
    lines.push(row.map(escapeCsvField).join(","));
  }
  // CRLF per RFC 4180; also what Excel expects for reliable line breaks.
  return lines.join("\r\n");
}

export function downloadCsv(filename: string, csvContent: string): void {
  // Leading BOM so Excel (Windows in particular) opens the file as UTF-8
  // instead of guessing a legacy codepage and mangling non-ASCII names.
  const blob = new Blob(["﻿" + csvContent], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}
