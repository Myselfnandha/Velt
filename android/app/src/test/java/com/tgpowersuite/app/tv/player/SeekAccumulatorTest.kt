package com.tgpowersuite.app.tv.player

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SeekAccumulatorTest {

    @Test
    fun singleSeekForwardAndBackward() {
        val acc = SeekAccumulator(debounceMs = 260L)
        assertFalse(acc.hasPending())

        val targetFwd = acc.addSeek(currentPosMs = 30_000L, durationMs = 120_000L, deltaMs = 10_000L, nowMs = 1_000L)
        assertEquals(40_000L, targetFwd)
        assertTrue(acc.hasPending())
        assertEquals(40_000L, acc.pendingTargetOrNull())
        assertEquals(10_000L, acc.pendingDeltaMs())
        assertFalse(acc.shouldFlush(1_200L))
        assertTrue(acc.shouldFlush(1_260L))

        assertEquals(40_000L, acc.flush())
        assertFalse(acc.hasPending())

        val targetBack = acc.addSeek(currentPosMs = 40_000L, durationMs = 120_000L, deltaMs = -10_000L, nowMs = 2_000L)
        assertEquals(30_000L, targetBack)
        assertEquals(-10_000L, acc.pendingDeltaMs())
    }

    @Test
    fun repeatPressesAccumulate() {
        val acc = SeekAccumulator(debounceMs = 260L)
        assertEquals(60_000L, acc.addSeek(50_000L, 300_000L, 10_000L, nowMs = 100L))
        assertEquals(90_000L, acc.addSeek(50_000L, 300_000L, 30_000L, nowMs = 200L))
        assertEquals(120_000L, acc.addSeek(50_000L, 300_000L, 30_000L, nowMs = 300L))
        assertEquals(70_000L, acc.pendingDeltaMs())
        assertFalse(acc.shouldFlush(500L))
        assertTrue(acc.shouldFlush(560L))
        assertEquals(120_000L, acc.flush())
    }

    @Test
    fun directionReversalCancelsObsoleteTarget() {
        val acc = SeekAccumulator(debounceMs = 260L)
        assertEquals(80_000L, acc.addSeek(50_000L, 300_000L, 30_000L, nowMs = 100L))
        assertEquals(110_000L, acc.addSeek(50_000L, 300_000L, 30_000L, nowMs = 150L))

        val reversed = acc.addSeek(50_000L, 300_000L, -10_000L, nowMs = 200L)
        assertEquals(40_000L, reversed)
        assertEquals(-10_000L, acc.pendingDeltaMs())
        assertEquals(40_000L, acc.flush())
    }

    @Test
    fun clampsToZeroAndDurationBounds() {
        val acc = SeekAccumulator(debounceMs = 260L)

        assertEquals(0L, acc.addSeek(5_000L, 100_000L, -10_000L, nowMs = 10L))
        assertEquals(0L, acc.addSeek(5_000L, 100_000L, -30_000L, nowMs = 20L))
        assertEquals(0L, acc.flush())

        assertEquals(100_000L, acc.addSeek(95_000L, 100_000L, 10_000L, nowMs = 100L))
        assertEquals(100_000L, acc.addSeek(95_000L, 100_000L, 30_000L, nowMs = 150L))
        assertEquals(100_000L, acc.flush())
    }

    @Test
    fun flushClearsPendingStateAndReturnsNullWhenEmpty() {
        val acc = SeekAccumulator(debounceMs = 260L)
        assertNull(acc.flush())

        acc.addSeek(10_000L, 100_000L, 10_000L, nowMs = 100L)
        assertEquals(20_000L, acc.flush())
        assertNull(acc.pendingTargetOrNull())
        assertEquals(0L, acc.pendingDeltaMs())
        assertFalse(acc.hasPending())
        assertFalse(acc.shouldFlush(10_000L))
        assertNull(acc.flush())
    }

    @Test
    fun handlesZeroAndNegativeDurationGracefully() {
        val acc = SeekAccumulator(debounceMs = 260L)

        assertEquals(40_000L, acc.addSeek(10_000L, 0L, 30_000L, nowMs = 10L))
        assertEquals(40_000L, acc.flush())

        assertEquals(0L, acc.addSeek(5_000L, 0L, -10_000L, nowMs = 20L))
        assertEquals(0L, acc.flush())

        assertEquals(25_000L, acc.addSeek(15_000L, -1L, 10_000L, nowMs = 30L))
        assertEquals(25_000L, acc.flush())
    }

    @Test
    fun deterministicMillisecondSeekTargets() {
        val acc = SeekAccumulator(debounceMs = 260L)

        assertEquals(70_000L, acc.addSeek(60_000L, 600_000L, 10_000L, nowMs = 0L))
        assertEquals(70_000L, acc.flush())

        assertEquals(70_000L, acc.addSeek(60_000L, 600_000L, 10_000L, nowMs = 100L))
        assertEquals(80_000L, acc.addSeek(60_000L, 600_000L, 10_000L, nowMs = 150L))
        assertEquals(90_000L, acc.addSeek(60_000L, 600_000L, 10_000L, nowMs = 200L))
        assertEquals(90_000L, acc.flush())

        assertEquals(50_000L, acc.addSeek(60_000L, 600_000L, -10_000L, nowMs = 500L))
        assertEquals(50_000L, acc.flush())

        assertEquals("01:10", StreamAuthHeaders.formatDurationMs(70_000L))
        assertEquals("01:30", StreamAuthHeaders.formatDurationMs(90_000L))
        assertEquals("00:50", StreamAuthHeaders.formatDurationMs(50_000L))
    }
}
