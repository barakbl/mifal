// The Refine step's review types (#948).
/** A screen's review badge: reviewed (findings), clean (nothing found), changed (an Apply touched it after its last review). */
export type ReviewBadgeName = 'reviewed' | 'changed' | 'clean'
/** `GET/PUT .../design/settings`: a review starts by itself after each Apply (default on). */
export interface DesignSettings { auto_review: boolean }
