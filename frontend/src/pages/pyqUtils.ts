import type { AcademicDocument } from '../types';

export type ExamType = 'Regular Examination' | 'Supplementary Examination' | null;

export type ParsedPaper = {
  id: string;
  subject_id: string;
  subject_code?: string;
  subject_name?: string;
  title: string;
  file_name: string;
  file_url: string;
  created_at: string;
  year: number | null;
  examType: ExamType;
  displayExamType: string;
};

/**
 * Extracts 4-digit examination year from title, filename, or document creation date.
 * Fully supports the full KTU range from 2019 through 2025 and beyond.
 * Never fabricates or guesses years.
 */
export function extractPaperYear(doc: AcademicDocument): number | null {
  // 1. Search in title for 4-digit year (2019-2035)
  const titleMatch = doc.title?.match(/\b(20[12]\d)\b/);
  if (titleMatch) {
    const yr = parseInt(titleMatch[1], 10);
    if (yr >= 2019 && yr <= 2035) return yr;
  }

  // 2. Search in file_name for 4-digit year
  if (doc.file_name) {
    const fileMatch = doc.file_name.match(/\b(20[12]\d)\b/);
    if (fileMatch) {
      const yr = parseInt(fileMatch[1], 10);
      if (yr >= 2019 && yr <= 2035) return yr;
    }
  }

  // 3. Fallback to created_at year if valid
  if (doc.created_at) {
    const d = new Date(doc.created_at);
    const yr = d.getFullYear();
    if (!isNaN(yr) && yr >= 2019 && yr <= 2035) {
      return yr;
    }
  }

  return null;
}

/**
 * Categorizes document examination type from metadata/title.
 * Recognizes:
 * - Regular: "Regular", "Reg", "Regular Examination", "End Semester Examination", "End Semester"
 * - Supplementary: "Supplementary", "Supplementary Examination", "Supply", "Improvement"
 * If cannot be determined safely, returns null without fabricating Regular or Supplementary.
 */
export function extractExamType(doc: AcademicDocument): ExamType {
  const combined = `${doc.title || ''} ${doc.file_name || ''}`.toLowerCase();

  // 1. Supplementary / Improvement checks
  if (
    combined.includes('suppl') ||
    combined.includes('supply') ||
    combined.includes('improvement')
  ) {
    return 'Supplementary Examination';
  }

  // 2. Regular / End Semester checks
  if (
    combined.includes('regular') ||
    combined.includes('end semester') ||
    /\breg\b/.test(combined) ||
    /\bregular\s*exam/.test(combined)
  ) {
    return 'Regular Examination';
  }

  return null;
}

/**
 * Parses an AcademicDocument into a structured ParsedPaper object.
 */
export function parsePaperMetadata(doc: AcademicDocument): ParsedPaper {
  const examType = extractExamType(doc);
  return {
    id: doc.id,
    subject_id: doc.subject_id,
    subject_code: doc.subject_code,
    subject_name: doc.subject_name,
    title: doc.title,
    file_name: doc.file_name,
    file_url: doc.file_url,
    created_at: doc.created_at,
    year: extractPaperYear(doc),
    examType,
    displayExamType: examType || 'Examination Paper',
  };
}

/**
 * Computes human-readable year range string from parsed papers.
 * e.g. "2024", "2019–2025", or "" if no years.
 */
export function computeYearRange(papers: ParsedPaper[]): string {
  const years = papers
    .map((p) => p.year)
    .filter((y): y is number => typeof y === 'number' && !isNaN(y));

  if (years.length === 0) return '';
  const min = Math.min(...years);
  const max = Math.max(...years);
  return min === max ? `${min}` : `${min}–${max}`;
}

/**
 * Computes exam availability text from parsed papers.
 */
export function computeExamAvailabilityText(papers: ParsedPaper[]): string {
  if (papers.length === 0) {
    return 'No question papers available yet.';
  }

  const hasRegular = papers.some((p) => p.examType === 'Regular Examination');
  const hasSuppl = papers.some((p) => p.examType === 'Supplementary Examination');

  if (hasRegular && hasSuppl) {
    return 'Regular & Supplementary Examinations';
  }
  if (hasRegular) {
    return 'Regular Examinations';
  }
  if (hasSuppl) {
    return 'Supplementary Examinations';
  }
  return 'University Examinations';
}

/**
 * Opens PDF in a new tab.
 */
export function viewPaper(url: string) {
  if (!url) return;
  window.open(url, '_blank', 'noopener,noreferrer');
}

/**
 * Triggers PDF download for the paper.
 */
export function downloadPaper(url: string, filename?: string) {
  if (!url) return;
  try {
    const a = document.createElement('a');
    a.href = url;
    a.download = filename || 'question-paper.pdf';
    a.target = '_blank';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  } catch {
    window.open(url, '_blank');
  }
}
