import { Link } from 'react-router-dom';
import { Icon } from './Icons';

export interface SubjectCardData {
  id: string;
  code: string;
  name: string;
  status?: string;
  topicsStudied?: number;
  topicsCovered?: number;
  topicsTotal?: number;
  masteryPercentage?: number;
  tasksCompleted?: number;
  quizzesCompleted?: number;
  averageQuizPercentage?: number | null;
  weak?: boolean;
  documentCount?: number;
}

export default function SubjectCard({
  subject,
}: {
  subject: SubjectCardData;
}) {
  const isActive = subject.status === 'ACTIVE' || (subject.topicsStudied ?? 0) > 0 || (subject.masteryPercentage ?? 0) > 0;
  // Strictly evidence-based knowledge mastery percentage (0-100%)
  const knowledgePercent = Math.round(subject.masteryPercentage ?? 0);
  const coveredCount = subject.topicsCovered ?? 0;
  const totalCount = subject.topicsTotal ?? 5;

  // Curate dynamic icon & color
  const code = subject.code.toUpperCase();
  let iconName = 'book';
  let accent = 'var(--accent)';

  if (code.includes('301') || code.includes('DB')) {
    iconName = 'database';
    accent = '#2487ff';
  } else if (code.includes('303') || code.includes('OS')) {
    iconName = 'cpu';
    accent = '#28c76f';
  } else if (code.includes('305') || code.includes('NET') || code.includes('CN')) {
    iconName = 'network';
    accent = '#ff9f0a';
  } else if (code.includes('307') || code.includes('COMP') || code.includes('CD')) {
    iconName = 'code';
    accent = '#a855f7';
  } else if (code.includes('309') || code.includes('SE')) {
    iconName = 'layers';
    accent = '#ff375f';
  } else if (code.includes('311') || code.includes('ALGO') || code.includes('DAA')) {
    iconName = 'braces';
    accent = '#20d7e5';
  } else {
    iconName = 'book';
    accent = '#1683ff';
  }

  return (
    <Link
      to={`/subjects/${subject.id}`}
      className="subject-card"
      style={{ '--accent': accent } as any}
      onMouseEnter={() => import('../pages/SubjectDetails')}
      onFocus={() => import('../pages/SubjectDetails')}
    >
      <div className="subject-top">
        <div className="subject-icon">
          <Icon name={iconName} size={20} />
        </div>
        <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
          {subject.weak && (
            <span className="status-pill review" style={{ fontSize: 9, padding: '2px 6px' }}>
              Weak Area
            </span>
          )}
          <span className={`status-pill ${isActive ? 'active' : 'not-started'}`}>
            {isActive ? 'Active' : 'Available'}
          </span>
        </div>
      </div>

      <h3>{subject.name}</h3>
      <span className="code">{subject.code}</span>

      <div className="progress-row">
        <div className="progress-track">
          <div
            className="progress-fill"
            style={{ width: `${knowledgePercent}%`, background: isActive && knowledgePercent > 0 ? accent : 'var(--line)' }}
          />
        </div>
        <span>{knowledgePercent}%</span>
      </div>

      <div className="subject-meta">
        <span>
          {subject.topicsCovered !== undefined
            ? `Topics covered: ${coveredCount} / ${totalCount}`
            : subject.topicsStudied !== undefined && subject.topicsStudied > 0
            ? `${subject.topicsStudied} topics explored`
            : subject.documentCount !== undefined
            ? `${subject.documentCount} document${subject.documentCount !== 1 ? 's' : ''}`
            : 'Syllabus indexed'}
        </span>
        {subject.averageQuizPercentage !== null && subject.averageQuizPercentage !== undefined && (
          <span style={{ color: 'var(--muted)', fontWeight: 600 }}>
            {subject.averageQuizPercentage}% avg
          </span>
        )}
      </div>
    </Link>
  );
}
