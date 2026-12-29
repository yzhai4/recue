"""Input contract for the published short-stream benchmark, not a general IM parser."""


def validate(events):
    """Reject mislabeled sources or multiple office revisions for one build.

    Used before a replay at the CLI boundary, and in the offline receipt audit.
    This validation cannot turn an unsupported stream into a passing measurement.
    The scheduler still sees only signals that have arrived.
    """
    revisions, offices, ids = {}, {}, set()
    for x in events:
        if x.id in ids:
            raise ValueError("duplicate delivery id")
        ids.add(x.id)
        original = (x.source,x.body,x.project,x.job,x.channel)
        if revisions.setdefault(x.ref, original) != original:
            raise ValueError("changed content for the same revision")
        if x.channel in ("group","bot") and x.source!="office":
            raise ValueError("only office messages can use group/bot channels")
        if x.source=="office":
            if x.channel not in ("group","bot"):
                raise ValueError("unknown office channel")
            if offices.setdefault(x.job, (x.project,x.ref)) != (x.project,x.ref):
                raise ValueError("multiple office revisions need a trusted source lifecycle")
