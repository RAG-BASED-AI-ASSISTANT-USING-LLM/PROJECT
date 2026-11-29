import { useState, useEffect } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import ChatWidget from '../components/ChatWidget';
import ProgressCard from '../components/ProgressCard';
import SectionHeader from '../components/SectionHeader';
import SubjectCard, { type SubjectCardData } from '../components/SubjectCard';
import TaskCard from '../components/TaskCard';
import EmptyState from '../components/EmptyState';
import { api, apiCache } from '../services/api';
import type {
  ProgressOverview,
  SubjectProgressItem,
  RecentActivityItem,
  AdaptiveRecommendation,
  DailyTask,
  DashboardSummaryResponse,
} from '../types';

export default function Dashboard() {
  const { user, semester, refreshPoints } = useApp();
  const navigate = useNavigate();

  // Instant SWR Hydration: Render immediately if cached data is present
  const initialSummary = apiCache.peek<DashboardSummaryResponse>('dashboard_summary');

  const [loading, setLoading] = useState(!initialSummary);
  const [overview, setOverview] = useState<ProgressOverview | null>(initialSummary?.overview || null);
  const [subjects, setSubjects] = useState<SubjectCardData[]>(() => {
    if (!initialSummary?.active_subjects) return [];
    return initialSummary.active_subjects.map((s) => ({
      id: s.subject_id,
      code: s.subject_code,
      name: s.subject_name,
      status: s.status || 'AVAILABLE',
      topicsStudied: s.topics_studied ?? 0,
      topicsCovered: s.topics_covered ?? 0,
      topicsTotal: s.topics_total ?? 5,
      masteryPercentage: s.mastery_percentage ?? 0,
      tasksCompleted: s.tasks_completed ?? 0,
      quizzesCompleted: s.quizzes_completed ?? 0,
      averageQuizPercentage: s.average_quiz_percentage ?? null,
      weak: (s.weak_topic_count ?? 0) > 0,
      documentCount: s.document_count ?? 0,
    }));
  });
  const [recentActivity, setRecentActivity] = useState<RecentActivityItem | null>(() => {
    return initialSummary?.recent_activity && initialSummary.recent_activity.length > 0
      ? initialSummary.recent_activity[0]
      : null;
  });
  const [recommendations, setRecommendations] = useState<AdaptiveRecommendation[]>([]);
  const [todayTask, setTodayTask] = useState<DailyTask | null>(initialSummary?.today_task || null);

  // Time-of-day greeting
  const hour = new Date().getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
  const displayName = user?.username || 'Student';

  useEffect(() => {
    // Idle prefetch of primary next route (Subjects) after initial dashboard render
    const timer = setTimeout(() => {
      import('./Subjects');
    }, 1200);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    loadDashboardData();
  }, [semester]);

  async function loadDashboardData() {
    // Only show loading indicator if we have zero cached data to display
    if (!apiCache.peek('dashboard_summary')) {
      setLoading(true);
    }
    try {
      // 1. Fetch consolidated dashboard summary in single fast request
      const summary = await api.dashboard.summary();
      
      setOverview(summary.overview);
      if (summary.recent_activity && summary.recent_activity.length > 0) {
        setRecentActivity(summary.recent_activity[0]);
      } else {
        setRecentActivity(null);
      }
      setTodayTask(summary.today_task || null);

      // Seed academic subjects cache for instant Subjects page navigation
      if (summary.active_subjects && summary.active_subjects.length > 0) {
        const parts = (semester || 'S7 CSE').split(' ');
        const semFilter = parts[0] || 'S7';
        const branchFilter = parts[1] || 'CSE';
        const key = `?branch=${branchFilter}&semester=${semFilter}`;
        const cacheKey = `academic_subjects_${key}`;
        if (!apiCache.peek(cacheKey)) {
          apiCache.set(cacheKey, {
            items: summary.active_subjects.map((s) => ({
              id: s.subject_id,
              code: s.subject_code,
              name: s.subject_name,
              branch: branchFilter,
              semester: semFilter,
              document_count: s.document_count ?? 0,
              created_at: new Date().toISOString(),
              updated_at: new Date().toISOString(),
            })),
            total: summary.active_subjects.length,
          });
        }
      }

      const mergedCards: SubjectCardData[] = (summary.active_subjects || []).map((s) => ({
        id: s.subject_id,
        code: s.subject_code,
        name: s.subject_name,
        status: s.status || 'AVAILABLE',
        topicsStudied: s.topics_studied ?? 0,
        topicsCovered: s.topics_covered ?? 0,
        topicsTotal: s.topics_total ?? 5,
        masteryPercentage: s.mastery_percentage ?? 0,
        tasksCompleted: s.tasks_completed ?? 0,
        quizzesCompleted: s.quizzes_completed ?? 0,
        averageQuizPercentage: s.average_quiz_percentage ?? null,
        weak: (s.weak_topic_count ?? 0) > 0,
        documentCount: s.document_count ?? 0,
      }));

      setSubjects(mergedCards);
      setLoading(false);

      // 2. Fetch secondary recommendations non-blockingly
      api.adaptive.recommendations(3).then((recsRes) => {
        if (recsRes?.items) {
          setRecommendations(recsRes.items);
        }
      }).catch(() => {
        // Non-blocking fallback
      });
    } catch {
      // Fallback in case of network anomaly
    } finally {
      setLoading(false);
    }
  }

  function handleTaskUpdated() {
    loadDashboardData();
    refreshPoints();
  }

  return (
    <>
      {/* Welcome Banner */}
      <div className="welcome-row">
        <div>
          <h1>
            {greeting}, {displayName} <span>👋</span>
          </h1>
          <p>Verified, curriculum-grounded learning for KTU engineering.</p>
        </div>

        <div className="semester-select">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Icon name="graduation" size={18} />
            <span style={{ fontWeight: 600, fontSize: 13 }}>{semester}</span>
          </div>
          <button
            onClick={() => navigate('/settings')}
            style={{ background: 'transparent', color: 'var(--muted)', cursor: 'pointer', padding: 0 }}
            title="Change semester in settings"
          >
            <Icon name="chevronRight" size={16} />
          </button>
        </div>

        <blockquote>
          “Consistency in study today
          <br />
          builds verified engineering excellence tomorrow.”
        </blockquote>
      </div>

      {/* Main Grid: Assistant Hero + Real Progress Card */}
      <div className="dashboard-grid">
        <ChatWidget />
        <ProgressCard overview={overview} todayTask={todayTask} />
      </div>

      {/* Daily Focus Section */}
      <div style={{ marginTop: 28 }}>
        <TaskCard onTaskUpdated={handleTaskUpdated} initialTask={todayTask} />
      </div>

      {/* Subjects Section */}
      <div style={{ marginTop: 32 }}>
        <SectionHeader
          title={`Your KTU Subjects (${semester})`}
          subtitle="Curriculum syllabus, lecture notes, and knowledge checks"
          to="/subjects"
        />

        {loading ? (
          <div style={{ padding: '36px 0', textAlign: 'center', color: 'var(--muted)', fontSize: 13 }}>
            <Icon name="sparkles" size={24} className="spin-icon" />
            <p style={{ margin: '8px 0 0' }}>Loading semester subjects from KTU database...</p>
          </div>
        ) : subjects.length > 0 ? (
          <div className="subjects-grid">
            {subjects.map((s) => (
              <SubjectCard key={s.id} subject={s} />
            ))}
          </div>
        ) : (
          <EmptyState
            icon="subjects"
            title="No Subjects Configured"
            description={`No subjects are active yet for ${semester}. You can switch your active semester in settings or check admin console.`}
            actionText="Go to Settings"
            actionTo="/settings"
          />
        )}
      </div>

      {/* Bottom Grid: Continue Learning + Recommended For You */}
      <div className="bottom-grid" style={{ marginTop: 36 }}>
        {/* Continue Learning */}
        <section>
          <SectionHeader
            title="Continue Learning"
            subtitle="Pick up where you left off"
            to="/progress"
          />

          {recentActivity ? (
            <div className="continue-card">
              <div className="lesson-icon">
                <Icon
                  name={
                    recentActivity.activity_type.includes('QUIZ')
                      ? 'target'
                      : recentActivity.activity_type.includes('TASK')
                      ? 'zap'
                      : 'messageSquare'
                  }
                  size={26}
                />
              </div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <small>
                  {recentActivity.subject_code ? `${recentActivity.subject_code} • ` : ''}
                  {recentActivity.activity_type}
                </small>
                <h3>{recentActivity.topic || recentActivity.query || 'KTU Academic Study'}</h3>
                <p>
                  {recentActivity.module ? `${recentActivity.module} · ` : ''}
                  via {recentActivity.source}
                </p>
              </div>
              <button
                className="primary-btn"
                onClick={() =>
                  recentActivity.topic
                    ? navigate(`/assistant?topic=${encodeURIComponent(recentActivity.topic)}`)
                    : navigate('/assistant')
                }
              >
                Continue
              </button>
            </div>
          ) : (
            <div className="continue-card empty-continue">
              <div className="lesson-icon" style={{ background: 'var(--panel3)', color: 'var(--muted)' }}>
                <Icon name="sparkles" size={24} />
              </div>
              <div style={{ flex: 1 }}>
                <small style={{ color: 'var(--muted)' }}>No Recent Activity</small>
                <h3 style={{ margin: '4px 0', fontSize: 14 }}>Start your first study session</h3>
                <p style={{ margin: 0, fontSize: 11, color: 'var(--muted)' }}>
                  Ask a question in the AI Assistant to begin tracking syllabus topics.
                </p>
              </div>
              <Link to="/assistant" className="primary-btn">
                Ask AI
              </Link>
            </div>
          )}
        </section>

        {/* Recommended For You */}
        <section>
          <SectionHeader
            title="Recommended for You"
            subtitle="Based on your performance & weak areas"
            to="/practice"
          />

          {recommendations.length > 0 ? (
            <div className="recommend-list">
              {recommendations.map((rec, i) => {
                const isHigh = rec.priority === 'HIGH';
                const isQuiz = rec.suggested_activity === 'QUIZ';
                const linkTo = isQuiz
                  ? '/practice'
                  : `/assistant?topic=${encodeURIComponent(rec.topic || '')}`;

                return (
                  <Link to={linkTo} key={i}>
                    <Icon
                      name={isQuiz ? 'target' : 'brain'}
                      size={18}
                      style={{ color: isHigh ? 'var(--danger)' : 'var(--accent)' }}
                    />
                    <span>
                      <b>
                        {rec.subject_code ? `${rec.subject_code} · ` : ''}
                        {rec.topic}
                      </b>
                      <small>{rec.reason}</small>
                    </span>
                    <Icon name="chevronRight" size={16} />
                  </Link>
                );
              })}
            </div>
          ) : (
            <div className="recommend-list">
              <Link to="/practice">
                <Icon name="target" size={18} />
                <span>
                  <b>Take Today’s Knowledge Check</b>
                  <small>Diagnostic evaluation of KTU core topics</small>
                </span>
                <Icon name="chevronRight" size={16} />
              </Link>
              <Link to="/assistant?mode=explain">
                <Icon name="lightbulb" size={18} />
                <span>
                  <b>Explore a Complex Topic</b>
                  <small>Step-by-step grounded syllabus explanation</small>
                </span>
                <Icon name="chevronRight" size={16} />
              </Link>
              <Link to="/pyqs">
                <Icon name="file" size={18} />
                <span>
                  <b>Review Previous Year Questions</b>
                  <small>Examine recurring question patterns</small>
                </span>
                <Icon name="chevronRight" size={16} />
              </Link>
            </div>
          )}
        </section>
      </div>
    </>
  );
}
