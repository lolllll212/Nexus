// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { IntelligenceView } from '../pages/workspace/IntelligenceView';
import { ToastProvider } from '../pages/workspace/ViewPrimitives';

const apiMocks = vi.hoisted(() => ({
  getDashboardIntelligence: vi.fn(),
  verifySourceSmt: vi.fn(),
  checkPlanCoverage: vi.fn(),
}));

vi.mock('../services/api', () => ({ api: apiMocks }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

async function flush(): Promise<void> {
  for (let i = 0; i < 6; i += 1) {
    await Promise.resolve();
  }
}

describe('IntelligenceView', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    (globalThis as Record<string, unknown>)[ACT_ENV] = true;
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    vi.clearAllMocks();
  });

  afterEach(async () => {
    await act(async () => {
      root.unmount();
    });
    container.remove();
  });

  it('renders live Z3, spectral entropy, hexagonal audit, and runs SMT + plan checks', async () => {
    apiMocks.getDashboardIntelligence.mockResolvedValue({
      generated_at: '2026-12-20T03:00:00Z',
      z3: {
        available: true,
        version: '5.5.0',
        obligations: ['div_by_zero', 'sqrt_domain', 'log_domain', 'index_bounds'],
      },
      spectral: {
        summary: '40 entities x 3 constraints | S_SVD=1.20 bits | area-law',
        entanglement: {
          spectral_entropy_bits: 1.2,
          renyi2_entropy_bits: 0.95,
          participation_ratio: 1.93,
          truncation_error: 0.04,
          effective_rank: 3,
          is_volume_law: false,
          max_entropy_bits: 1.58,
          top_weight: 0.68,
          saturation: 0.76,
        },
        density: 0.35,
        files_scanned: 80,
        entities: 40,
        dependencies: 120,
        truncated: false,
        top_entities: [{ entity: 'domain/entities/tool.py', weight: 12.5 }],
      },
      hexagonal: {
        domain_pure: true,
        application_independent: true,
        domain_violations: [],
        application_violations: [],
        route_adapter_import_count: 23,
        route_adapter_imports: [
          {
            file: 'src/nexus/infrastructure/api/routes/system.py',
            line: 10,
            import: 'nexus.infrastructure.adapters.persistence.autonomy_run_store',
          },
        ],
      },
      plans: {
        active: [],
        draft: [],
        done_count: 14,
        editable_roots: ['src', 'tests', 'web'],
      },
      tool_stats: null,
    });

    apiMocks.verifySourceSmt.mockResolvedValue({
      path: '<snippet>',
      available: true,
      queries: 2,
      functions: ['safe_ratio'],
      elapsed_ms: 4.2,
      proved: 2,
      unproved: 0,
      obligation_entropy_bits: 0,
      findings: [
        {
          kind: 'div_by_zero',
          subject: '<snippet>::safe_ratio',
          status: 'proved',
          detail: 'divisor is provably nonzero',
          counterexample: {},
        },
      ],
    });

    apiMocks.checkPlanCoverage.mockResolvedValue({
      allowed: false,
      status: 'no_active_plan',
      path: 'src/nexus/application/analysis/smt.py',
      root: 'src',
      plan_id: null,
      reason: "no in_progress plan covers 'src/nexus/application/analysis/smt.py'",
      active_plans: [],
      draft_plans: [],
      suggested_fix: 'Create and begin a bounded plan before editing.',
      suggested_command: 'python scripts/plan_comm.py plan --agent nexus --title "Edit smt"',
    });

    await act(async () => {
      root.render(
        <ToastProvider>
          <IntelligenceView />
        </ToastProvider>,
      );
      await flush();
    });

    expect(container.textContent).toContain('v5.5.0');
    expect(container.textContent).toContain('1.20 b');
    expect(container.textContent).toContain('Clean');

    const buttons = Array.from(container.querySelectorAll('button'));
    const runProofBtn = buttons.find((b) => /run z3 proof/i.test(b.textContent ?? ''));
    const checkGateBtn = buttons.find((b) => /check gate/i.test(b.textContent ?? ''));
    expect(runProofBtn).toBeTruthy();
    expect(checkGateBtn).toBeTruthy();

    await act(async () => {
      runProofBtn?.click();
      await flush();
    });
    expect(container.textContent).toContain('divisor is provably nonzero');

    await act(async () => {
      checkGateBtn?.click();
      await flush();
    });
    expect(container.textContent).toContain('no_active_plan');
  });
});
