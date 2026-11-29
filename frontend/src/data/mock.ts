/**
 * DEPRECATED: Mock user data has been replaced with real backend API integration.
 * All user progress, subjects, achievements, daily tasks, and exam practice are
 * fetched directly from the PADAM backend APIs.
 */
import type { Achievement, PracticeItem, Subject } from '../types';

export const subjects: Subject[] = [];
export const achievements: Achievement[] = [];
export const practice: PracticeItem[] = [];
export const leaderboard: Array<{ rank: number; name: string; points: number; streak: number }> = [];
