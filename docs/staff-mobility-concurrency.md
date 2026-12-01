# Staff mobility concurrency (D06/E06)

Employee-row locking is shared between staff transfer approval and new equipment registration, historical handover creation, patrol scheduling, and generic deployment creation/update. Recheck live holder/branch/role/grant after acquiring the lock. Transfer approval locks only its own record then employee, not joined branch/user rows. Transfer clearance now checks all scheduled/in-progress patrol rounds. Legacy employee edits recheck scope under the employee lock even with optional admission policy disabled.

Two real PostgreSQL concurrent API tests cover equipment custody and ended-duty handover against transfer. Exactly one incompatible mutation may succeed. This does not establish serialization for every admin/CLI, generic shift-supervisor or branch-status/grant editing path. Those require continued review. No production changes.
