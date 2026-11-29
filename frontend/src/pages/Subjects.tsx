import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import PageHeader from '../components/PageHeader';
import SectionHeader from '../components/SectionHeader';
import SubjectCard, { type SubjectCardData } from '../components/SubjectCard';
import EmptyState from '../components/EmptyState';
import LoadingState from '../components/LoadingState';
import { api, apiCache } from '../services/api';
import type { SubjectProgressItem, AcademicSubject } from '../types';

export default function Subjects() {
  const { semester } = useApp();

  const parts = (semester || 'S7 CSE').split(' ');
  const semFilter = parts[0] || 'S7';
  const branchFilter = parts[1] || 'CSE';
  const queryKey = `?branch=${branchFilter}&semester=${semFilter}`;
  const initialCache = apiCache.peek<{ items: AcademicSubject[]; total: number }>(`academic_subjects_${queryKey}`);

  const [subjects, setSubjects] = useState<SubjectCardData[]>(() => {
    if (!initialCache?.items) return [];
    return initialCache.items.map((s) => ({
      id: s.id,
      code: s.code,
      name: s.name,
      status: 'AVAILABLE',
      topicsStudied: 0,
      topicsCovered: 0,
      topicsTotal: 5,
      masteryPercentage: 0,
      tasksCompleted: 0,
      quizzesCompleted: 0,
      averageQuizPercentage: null,
      weak: false,
      documentCount: s.document_count,
    }));
  });
  const [loading, setLoading] = useState(!initialCache);
  const [search, setSearch] = useState('');

  useEffect(() => {
    loadSubjects();
  }, [semester]);

  async function loadSubjects() {
    if (!apiCache.peek(`academic_subjects_${queryKey}`)) {
      setLoading(true);
    }
    try {
      const parts = (semester || 'S7 CSE').split(' ');
      const semFilter = parts[0] || 'S7';
      const branchFilter = parts[1] || 'CSE';

      // 1. Fetch core subjects first and render immediately
      const acadRes = await api.academic.getSubjects({ semester: semFilter, branch: branchFilter });
      const academicList = acadRes?.items || [];

      const seenIds = new Set<string>();
      const seenAcademicKeys = new Set<string>();
      const initialCards: SubjectCardData[] = [];

      for (const s of academicList) {
        const academicKey = `${(s.branch || '').toUpperCase()}-${(s.semester || '').toUpperCase()}-${s.code.trim().toUpperCase()}`;
        if (seenIds.has(s.id) || seenAcademicKeys.has(academicKey)) {
          continue;
        }
        seenIds.add(s.id);
        seenAcademicKeys.add(academicKey);

        initialCards.push({
          id: s.id,
          code: s.code,
          name: s.name,
          status: 'AVAILABLE',
          topicsStudied: 0,
          topicsCovered: 0,
          topicsTotal: 5,
          masteryPercentage: 0,
          tasksCompleted: 0,
          quizzesCompleted: 0,
          averageQuizPercentage: null,
          weak: false,
          documentCount: s.document_count,
        });
      }

      setSubjects(initialCards);
      setLoading(false); // Render subjects immediately without blocking on secondary metadata

      // 2. Non-blocking asynchronous progress metadata enrichment
      api.progress.subjects().then((progRes) => {
        if (!progRes?.items) return;
        const progressMap = new Map<string, SubjectProgressItem>();
        for (const item of progRes.items) {
          progressMap.set(item.subject_id, item);
          progressMap.set(item.subject_code, item);
        }

        setSubjects((prev) =>
          prev.map((card) => {
            const prog = progressMap.get(card.id) || progressMap.get(card.code);
            if (!prog) return card;
            return {
              ...card,
              status: prog.status || card.status,
              topicsStudied: prog.topics_studied ?? card.topicsStudied,
              topicsCovered: prog.topics_covered ?? 0,
              topicsTotal: prog.topics_total ?? 5,
              masteryPercentage: prog.mastery_percentage ?? 0,
              tasksCompleted: prog.tasks_completed ?? card.tasksCompleted,
              quizzesCompleted: prog.quizzes_completed ?? card.quizzesCompleted,
              averageQuizPercentage: prog.average_quiz_percentage ?? card.averageQuizPercentage,
              weak: (prog.weak_topic_count ?? 0) > 0,
            };
          })
        );
      }).catch(() => {
        // Optional metadata error is non-fatal: subject cards remain visible
      });
    } catch {
      // Graceful fallback
      setLoading(false);
    }
  }

  const filtered = subjects.filter(
    (s) =>
      s.code.toLowerCase().includes(search.toLowerCase()) ||
      s.name.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <>
      <PageHeader
        eyebrow={`${semester} CURRICULUM`}
        title="Your Subjects"
        description="Explore your KTU semester subjects, syllabus modules, notes, and academic resources."
      >
        <Link to="/practice" className="outline-btn" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <Icon name="target" size={15} />
          <span>Knowledge Check</span>
        </Link>
      </PageHeader>

      <div style={{ display: 'flex', gap: 12, marginBottom: 24, alignItems: 'center' }}>
        <div className="searchbar" style={{ maxWidth: 420 }}>
          <Icon name="search" size={16} />
          <input
            type="text"
            placeholder="Filter subjects by code or name..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ border: 0, outline: 0, background: 'transparent', color: 'var(--text)', width: '100%', fontSize: 13 }}
          />
          {search && (
            <button
              onClick={() => setSearch('')}
              style={{ background: 'transparent', border: 0, color: 'var(--muted)', cursor: 'pointer', padding: 0 }}
            >
              ✕
            </button>
          )}
        </div>
      </div>

      <SectionHeader
        title={`All Subjects (${filtered.length})`}
        subtitle={`Syllabus courses registered under ${semester}`}
      />

      {loading ? (
        <LoadingState message="Loading KTU subjects..." subtext="Retrieving verified syllabus metadata" />
      ) : filtered.length > 0 ? (
        <div className="subjects-grid large">
          {filtered.map((s) => (
            <SubjectCard key={s.id} subject={s} />
          ))}
        </div>
      ) : (
        <EmptyState
          icon="subjects"
          title={search ? 'No matching subjects' : 'No Subjects Found'}
          description={
            search
              ? `No subjects match "${search}". Try searching by another code or name.`
              : `No curriculum subjects have been uploaded for ${semester} yet. Check back or change your semester in settings.`
          }
          actionText={search ? 'Clear Search' : 'Go to Settings'}
          onAction={search ? () => setSearch('') : undefined}
          actionTo={search ? undefined : '/settings'}
        />
      )}

      <section className="info-banner" style={{ marginTop: 36 }}>
        <div>
          <h3 style={{ margin: '0 0 4px', fontSize: 15 }}>Need guidance on what to study?</h3>
          <p style={{ margin: 0, color: 'var(--muted)', fontSize: 12 }}>
            Open the AI Assistant to receive a step-by-step personalized study plan based on your weak topics.
          </p>
        </div>
        <Link to="/assistant" className="primary-btn" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <span>Open AI Assistant</span>
          <span>→</span>
        </Link>
      </section>
    </>
  );
}
