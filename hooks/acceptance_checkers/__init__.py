"""
Acceptance Checkers - acceptance-gate-hook 的模組化檢查器

每個 checker 負責單一檢查職責，由 orchestrator (acceptance-gate-hook.py) 協調呼叫。
"""

from acceptance_checkers.ticket_parser import (
    extract_children_from_frontmatter,
    get_ticket_status,
    get_ticket_type,
    is_doc_type,
    is_ana_type,
)
from acceptance_checkers.children_checker import (
    check_children_completed,
    check_children_completed_from_frontmatter,
    collect_incomplete_descendants_from_frontmatter,
)
from acceptance_checkers.acceptance_checker import (
    has_acceptance_record,
    verify_acceptance_record,
)
from acceptance_checkers.error_pattern_checker import (
    check_error_pattern_conflicts,
)
from acceptance_checkers.error_pattern_attribution import (
    filter_error_patterns_by_ticket_scope,
)
from acceptance_checkers.five_w1h_checker import (
    check_5w1h_completeness,
)
from acceptance_checkers.execution_log_checker import (
    check_execution_log_filled,
)
from acceptance_checkers.custom_h2_checker import (
    check_custom_h2_sections,
    find_custom_h2_sections,
)
from acceptance_checkers.self_check_visibility_checker import (
    check_self_check_visibility,
)
from acceptance_checkers.ana_spawned_checker import (
    extract_spawned_tickets_from_frontmatter,
    check_ana_has_spawned_tickets,
)
from acceptance_checkers.ana_spawn_consistency_checker import (
    check_ana_spawn_consistency,
    collect_reverse_lineage_ids,
)
from acceptance_checkers.sibling_checker import (
    find_pending_sibling_tickets,
    rank_sibling_tickets,
)
from acceptance_checkers.multi_view_checker import (
    check_multi_view_status,
)
from acceptance_checkers.spawn_request_checker import (
    check_spawn_requests,
)
from acceptance_checkers.phase4_review_checker import (
    check_phase4_review_evidence,
)
from acceptance_checkers.god_ticket_scale_checker import (
    check_god_ticket_scale,
)
from acceptance_checkers.responsibility_scope_checker import (
    check_file_scope_diversity,
)
from acceptance_checkers.hook_protection_acceptance_checker import (
    check_hook_protection_acceptance,
    touches_hook_protection_scope,
)
from acceptance_checkers.experiment_artifact_checker import (
    check_experiment_artifact_residual,
)
