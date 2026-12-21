import { useState, useRef, useEffect } from 'react';
import writeXlsxFile, { type Row } from 'write-excel-file/browser';
import jsPDF from 'jspdf';
import autoTable from 'jspdf-autotable';
import { Download } from 'lucide-react';

interface ExportMenuProps {
  data: any[];
  filename: string;
  columns: { header: string; key: string }[];
  title: string;
}

/**
 * Neutralize spreadsheet formula-injection prefixes (=, +, -, @, \t, \r)
 * by prefixing a leading apostrophe for untrusted text values.
 */
function sanitizeSpreadsheetCell(val: unknown): string | number | boolean {
  if (val === null || undefined === val) return '';
  if (typeof val === 'number') return Number.isFinite(val) ? val : '';
  if (typeof val === 'boolean') return val;
  const str = String(val);
  if (/^(?:[\t\r\n]|\s*[=+\-@\uFF1D\uFF0B\uFF0D\uFF20])/u.test(str)) {
    return `'${str}`;
  }
  return str;
}

function formatCsvCell(val: unknown): string {
  const sanitized = sanitizeSpreadsheetCell(val);
  const str = String(sanitized);
  if (/[",\n\r]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

function toXlsxCell(val: unknown) {
  const clean = sanitizeSpreadsheetCell(val);
  if (typeof clean === 'number') return { type: Number, value: clean };
  if (typeof clean === 'boolean') return { type: Boolean, value: clean };
  return { type: String, value: String(clean) };
}

export function ExportMenu({ data, filename, columns, title }: ExportMenuProps) {
  const [isOpen, setIsOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  // Close menu on click outside
  useEffect(() => {
    const handleClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setIsOpen(false);
    };
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, []);

  const downloadBlob = (blob: Blob, name: string) => {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const handleExportJSON = () => {
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    downloadBlob(blob, `${filename}.json`);
    setIsOpen(false);
  };

  const handleExportCSV = () => {
    if (data.length === 0) return;
    const headers = columns.map(c => formatCsvCell(c.header)).join(',');
    const rows = data.map(row => columns.map(c => formatCsvCell(row[c.key])).join(','));
    const csvContent = [headers, ...rows].join('\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    downloadBlob(blob, `${filename}.csv`);
    setIsOpen(false);
  };

  const handleExportXLSX = async () => {
    if (data.length === 0) return;
    const headerRow = columns.map(c => ({
      value: String(sanitizeSpreadsheetCell(c.header)),
      fontWeight: 'bold' as const,
    }));
    const bodyRows = data.map(row => columns.map(c => toXlsxCell(row[c.key])));
    const sheetData: Row[] = [headerRow, ...bodyRows];
    const blob = await writeXlsxFile(sheetData, {
      sheet: 'Export',
    }).toBlob();
    downloadBlob(blob, `${filename}.xlsx`);
    setIsOpen(false);
  };

  const handleExportPDF = () => {
    const doc = new jsPDF('landscape');

    // Add Brand Header
    doc.setFillColor(8, 12, 22); // Dark background
    doc.rect(0, 0, doc.internal.pageSize.width, 30, 'F');

    doc.setTextColor(90, 200, 250); // Sky Blue #5ac8fa
    doc.setFontSize(16);
    doc.setFont('helvetica', 'bold');
    doc.text("NEO-Sentinel — Telemetry & Model Evaluation Report", 14, 20);

    doc.setTextColor(255, 255, 255);
    doc.setFontSize(10);
    doc.setFont('helvetica', 'normal');
    doc.text(title, doc.internal.pageSize.width - 14, 20, { align: 'right' });

    // Table
    const tableBody = data.map(row => columns.map(c => String(row[c.key] ?? '')));
    const tableHeaders = [columns.map(c => c.header)];

    autoTable(doc, {
      startY: 35,
      head: tableHeaders,
      body: tableBody,
      theme: 'grid',
      headStyles: { fillColor: [90, 200, 250], textColor: [0, 0, 0], fontStyle: 'bold' },
      styles: { fontSize: 8, cellPadding: 3, textColor: [40, 40, 40] },
      alternateRowStyles: { fillColor: [245, 245, 245] },
    });

    doc.save(`${filename}.pdf`);
    setIsOpen(false);
  };

  return (
    <div className="relative" ref={menuRef}>
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="flex items-center gap-2 bg-[rgba(150,190,255,0.05)] border border-[rgba(150,190,255,0.2)] hover:bg-[rgba(150,190,255,0.1)] hover:border-primary px-3 py-1.5 rounded-lg text-sm text-[#eef3ff] font-mono transition-colors"
      >
        <Download size={14} /> Export
      </button>

      {isOpen && (
        <div className="absolute right-0 top-full mt-2 w-40 bg-[rgba(12,16,28,0.95)] backdrop-blur-lg border border-[rgba(150,190,255,0.2)] rounded-lg shadow-xl z-50 overflow-hidden flex flex-col font-mono text-sm">
          <button onClick={handleExportCSV} className="text-left px-4 py-2 text-[#c7d3ee] hover:bg-[rgba(150,190,255,0.1)] hover:text-[#eef3ff] transition-colors border-b border-[rgba(150,190,255,0.1)]">
            Download .CSV
          </button>
          <button onClick={handleExportJSON} className="text-left px-4 py-2 text-[#c7d3ee] hover:bg-[rgba(150,190,255,0.1)] hover:text-[#eef3ff] transition-colors border-b border-[rgba(150,190,255,0.1)]">
            Download .JSON
          </button>
          <button onClick={handleExportXLSX} className="text-left px-4 py-2 text-[#c7d3ee] hover:bg-[rgba(150,190,255,0.1)] hover:text-[#eef3ff] transition-colors border-b border-[rgba(150,190,255,0.1)]">
            Download .XLSX
          </button>
          <button onClick={handleExportPDF} className="text-left px-4 py-2 text-primary-bright hover:bg-primary/20 transition-colors font-bold">
            Download .PDF
          </button>
        </div>
      )}
    </div>
  );
}
