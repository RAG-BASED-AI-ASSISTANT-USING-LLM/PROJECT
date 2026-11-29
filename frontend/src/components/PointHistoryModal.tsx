import React, { useEffect, useState } from 'react';
import { useApp } from '../store/AppContext';
import { api } from '../services/api';
import type { PointHistoryItem } from '../types';

export default function PointHistoryModal() {
  const { pointHistoryOpen, setPointHistoryOpen, points: fallbackPoints } = useApp();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [transactions, setTransactions] = useState<PointHistoryItem[]>([]);
  const [currentPoints, setCurrentPoints] = useState<number>(fallbackPoints);
  const [totalCount, setTotalCount] = useState(0);
  const [page, setPage] = useState(1);
  const pageSize = 15;

  useEffect(() => {
    if (pointHistoryOpen) {
      loadHistory(1);
    }
  }, [pointHistoryOpen]);

  const loadHistory = async (targetPage: number) => {
    setLoading(true);
    setError(null);
    try {
      const offset = (targetPage - 1) * pageSize;
      const res = await api.gamification.pointHistory(pageSize, offset);
      setTransactions(res.transactions);
      setCurrentPoints(res.current_points);
      setTotalCount(res.total);
      setPage(targetPage);
    } catch (err: any) {
      setError(err?.message || 'Failed to load point history.');
    } finally {
      setLoading(false);
    }
  };

  if (!pointHistoryOpen) return null;

  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));

  // Group transactions by date heading (Today, Yesterday, or formatted date)
  const groupTransactions = (items: PointHistoryItem[]) => {
    const groups: { [key: string]: PointHistoryItem[] } = {};
    const today = new Date().toDateString();
    const yesterday = new Date(Date.now() - 86400000).toDateString();

    items.forEach((item) => {
      const d = new Date(item.created_at);
      const dateStr = d.toDateString();
      let label = dateStr;
      if (dateStr === today) {
        label = 'Today';
      } else if (dateStr === yesterday) {
        label = 'Yesterday';
      } else {
        label = d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
      }

      if (!groups[label]) {
        groups[label] = [];
      }
      groups[label].push(item);
    });

    return groups;
  };

  const grouped = groupTransactions(transactions);

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 9999,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '16px',
        backgroundColor: 'rgba(0, 0, 0, 0.65)',
        backdropFilter: 'blur(8px)',
        WebkitBackdropFilter: 'blur(8px)',
      }}
      onClick={() => setPointHistoryOpen(false)}
    >
      <div
        style={{
          width: '100%',
          maxWidth: '560px',
          maxHeight: '85vh',
          backgroundColor: 'var(--color-bg-surface, #1e1e24)',
          color: 'var(--color-text-primary, #ffffff)',
          borderRadius: '20px',
          border: '1px solid var(--color-border-subtle, rgba(255, 255, 255, 0.1))',
          boxShadow: '0 24px 60px rgba(0, 0, 0, 0.45)',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
          animation: 'fadeIn 0.2s cubic-bezier(0.16, 1, 0.3, 1)',
        }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div
          style={{
            padding: '24px 24px 16px 24px',
            borderBottom: '1px solid var(--color-border-subtle, rgba(255, 255, 255, 0.08))',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <span style={{ fontSize: '20px', color: '#f59e0b' }}>✦</span>
              <h2 style={{ margin: 0, fontSize: '1.25rem', fontWeight: 600, letterSpacing: '-0.02em' }}>
                Point History
              </h2>
            </div>
            <p style={{ margin: '4px 0 0 0', fontSize: '0.85rem', color: 'var(--color-text-secondary, #9ca3af)' }}>
              Server-authoritative transaction record
            </p>
          </div>
          <button
            onClick={() => setPointHistoryOpen(false)}
            aria-label="Close"
            style={{
              background: 'transparent',
              border: 'none',
              cursor: 'pointer',
              color: 'var(--color-text-secondary, #9ca3af)',
              padding: '6px',
              borderRadius: '8px',
              fontSize: '18px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            ✕
          </button>
        </div>

        {/* Hero Current Balance Card */}
        <div
          style={{
            margin: '16px 24px 12px 24px',
            padding: '16px 20px',
            borderRadius: '14px',
            background: 'linear-gradient(135deg, rgba(245, 158, 11, 0.12), rgba(234, 88, 12, 0.06))',
            border: '1px solid rgba(245, 158, 11, 0.25)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <div>
            <span style={{ fontSize: '0.8rem', textTransform: 'uppercase', letterSpacing: '0.05em', color: '#f59e0b', fontWeight: 600 }}>
              Current Points
            </span>
            <div style={{ fontSize: '1.75rem', fontWeight: 700, color: 'var(--color-text-primary, #ffffff)', marginTop: '2px', letterSpacing: '-0.02em' }}>
              <span style={{ color: '#f59e0b', marginRight: '6px' }}>✦</span>
              {currentPoints.toLocaleString()}
            </div>
          </div>
          <div style={{ textAlign: 'right', fontSize: '0.8rem', color: 'var(--color-text-secondary, #9ca3af)' }}>
            <div>{totalCount} total events</div>
            <div style={{ marginTop: '2px' }}>Currency: ✦</div>
          </div>
        </div>

        {/* Scrollable Transaction List */}
        <div
          style={{
            flex: 1,
            overflowY: 'auto',
            padding: '8px 24px 16px 24px',
          }}
        >
          {loading ? (
            <div style={{ textAlign: 'center', padding: '40px 0', color: 'var(--color-text-secondary, #9ca3af)' }}>
              <div style={{ display: 'inline-block', width: '24px', height: '24px', border: '3px solid rgba(245, 158, 11, 0.3)', borderTopColor: '#f59e0b', borderRadius: '50%', animation: 'spin 1s linear infinite' }} />
              <div style={{ marginTop: '10px', fontSize: '0.85rem' }}>Loading transactions...</div>
            </div>
          ) : error ? (
            <div style={{ textAlign: 'center', padding: '30px 0', color: '#ef4444', fontSize: '0.9rem' }}>
              {error}
              <div style={{ marginTop: '12px' }}>
                <button
                  onClick={() => loadHistory(page)}
                  style={{
                    padding: '6px 14px',
                    borderRadius: '8px',
                    border: '1px solid #ef4444',
                    background: 'transparent',
                    color: '#ef4444',
                    cursor: 'pointer',
                    fontSize: '0.85rem',
                  }}
                >
                  Retry
                </button>
              </div>
            </div>
          ) : transactions.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '40px 0', color: 'var(--color-text-secondary, #9ca3af)' }}>
              <div style={{ fontSize: '28px', marginBottom: '8px', color: '#f59e0b' }}>✦</div>
              <div style={{ fontWeight: 500, fontSize: '0.95rem' }}>No point transactions yet</div>
              <div style={{ fontSize: '0.8rem', marginTop: '4px' }}>
                Complete Daily Tasks, Knowledge Checks, or Exam Practice to earn ✦ points.
              </div>
            </div>
          ) : (
            Object.entries(grouped).map(([dateLabel, items]) => (
              <div key={dateLabel} style={{ marginBottom: '18px' }}>
                <div
                  style={{
                    fontSize: '0.75rem',
                    fontWeight: 600,
                    textTransform: 'uppercase',
                    letterSpacing: '0.06em',
                    color: 'var(--color-text-tertiary, #6b7280)',
                    marginBottom: '8px',
                    paddingLeft: '4px',
                  }}
                >
                  {dateLabel}
                </div>
                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '6px',
                  }}
                >
                  {items.map((tx) => (
                    <div
                      key={tx.id}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        padding: '10px 14px',
                        borderRadius: '12px',
                        backgroundColor: 'var(--color-bg-card, rgba(255, 255, 255, 0.03))',
                        border: '1px solid var(--color-border-subtle, rgba(255, 255, 255, 0.05))',
                      }}
                    >
                      <div style={{ flex: 1, minWidth: 0, paddingRight: '12px' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <span
                            style={{
                              fontWeight: 600,
                              fontSize: '0.9rem',
                              color: 'var(--color-text-primary, #ffffff)',
                            }}
                          >
                            {tx.activity_label}
                          </span>
                        </div>
                        <div
                          style={{
                            fontSize: '0.8rem',
                            color: 'var(--color-text-secondary, #9ca3af)',
                            marginTop: '2px',
                            whiteSpace: 'nowrap',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                          }}
                          title={tx.description}
                        >
                          {tx.description}
                        </div>
                        {tx.running_balance !== null && tx.running_balance !== undefined && (
                          <div
                            style={{
                              fontSize: '0.72rem',
                              color: 'var(--color-text-tertiary, #6b7280)',
                              marginTop: '2px',
                            }}
                          >
                            Balance: ✦ {tx.running_balance.toLocaleString()}
                          </div>
                        )}
                      </div>
                      <div style={{ textAlign: 'right', flexShrink: 0 }}>
                        <div
                          style={{
                            fontSize: '0.95rem',
                            fontWeight: 700,
                            color: tx.points >= 0 ? '#10b981' : '#ef4444',
                            letterSpacing: '-0.01em',
                          }}
                        >
                          ✦ {tx.points >= 0 ? `+${tx.points}` : tx.points}
                        </div>
                        <div
                          style={{
                            fontSize: '0.7rem',
                            color: 'var(--color-text-tertiary, #6b7280)',
                            marginTop: '2px',
                          }}
                        >
                          {new Date(tx.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ))
          )}
        </div>

        {/* Modal Pagination Footer */}
        {totalCount > pageSize && (
          <div
            style={{
              padding: '12px 24px',
              borderTop: '1px solid var(--color-border-subtle, rgba(255, 255, 255, 0.08))',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              fontSize: '0.85rem',
            }}
          >
            <div style={{ color: 'var(--color-text-secondary, #9ca3af)' }}>
              Page {page} of {totalPages}
            </div>
            <div style={{ display: 'flex', gap: '8px' }}>
              <button
                disabled={page <= 1 || loading}
                onClick={() => loadHistory(page - 1)}
                style={{
                  padding: '6px 12px',
                  borderRadius: '8px',
                  border: '1px solid var(--color-border-subtle, rgba(255, 255, 255, 0.15))',
                  background: 'transparent',
                  color: page <= 1 ? 'var(--color-text-disabled, #4b5563)' : 'var(--color-text-primary, #ffffff)',
                  cursor: page <= 1 ? 'not-allowed' : 'pointer',
                  fontSize: '0.8rem',
                }}
              >
                Previous
              </button>
              <button
                disabled={page >= totalPages || loading}
                onClick={() => loadHistory(page + 1)}
                style={{
                  padding: '6px 12px',
                  borderRadius: '8px',
                  border: '1px solid var(--color-border-subtle, rgba(255, 255, 255, 0.15))',
                  background: 'transparent',
                  color: page >= totalPages ? 'var(--color-text-disabled, #4b5563)' : 'var(--color-text-primary, #ffffff)',
                  cursor: page >= totalPages ? 'not-allowed' : 'pointer',
                  fontSize: '0.8rem',
                }}
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
