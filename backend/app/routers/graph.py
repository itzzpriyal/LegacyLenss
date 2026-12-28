from typing import Dict, List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.models import Dependency, Project, SourceFile, User
from app.schemas import (
    CallGraphEdge,
    CallGraphNode,
    CallGraphOut,
    DependencyGraph,
    GraphEdge,
    GraphNode,
)

router = APIRouter()


@router.get("/{project_id}/graph", response_model=DependencyGraph)
def get_graph(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.user_id and project.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not found")

    files = db.query(SourceFile).filter(SourceFile.project_id == project_id).all()
    deps = db.query(Dependency).filter(Dependency.project_id == project_id).all()

    nodes = [
        GraphNode(
            id=f.id,
            label=f.relative_path.split("/")[-1],
            risk_score=f.risk_score,
            risk_level=f.risk_level.value if f.risk_level else "Low",
            language=f.language,
            loc=f.loc,
            num_functions=f.num_functions,
            num_classes=f.num_classes,
        )
        for f in files
    ]

    edges = [
        GraphEdge(
            id=d.id,
            source=d.source_file_id,
            target=d.target_file_id,
            dep_type=d.dep_type,
        )
        for d in deps
    ]

    return DependencyGraph(nodes=nodes, edges=edges)


@router.get("/{project_id}/call-graph", response_model=CallGraphOut)
def get_call_graph(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Build function-level call graph across analyzed files with documented static resolution limits."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.user_id and project.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not found")

    files = db.query(SourceFile).filter(SourceFile.project_id == project_id).all()

    nodes: List[CallGraphNode] = []
    fn_index_by_file: Dict[str, Dict[str, str]] = {}
    global_fn_index: Dict[str, str] = {}

    for sf in files:
        fv = sf.feature_vector or {}
        fn_map: Dict[str, str] = {}
        for fn in fv.get("functions_detail", []):
            node_id = f"{sf.id}:{fn['name']}"
            fn_map[fn["name"]] = node_id
            global_fn_index.setdefault(fn["name"], node_id)
            nodes.append(CallGraphNode(
                id=node_id,
                function_name=fn["name"],
                file_path=sf.relative_path,
                file_id=sf.id,
                cyclomatic_complexity=fn.get("cyclomatic_complexity", 1.0),
                cognitive_complexity=fn.get("cognitive_complexity", 0.0),
                loc=fn.get("loc", 1),
            ))
        fn_index_by_file[sf.id] = fn_map

    edges: List[CallGraphEdge] = []
    edge_counter = 0
    for sf in files:
        fv = sf.feature_vector or {}
        local_map = fn_index_by_file.get(sf.id, {})
        for call in fv.get("calls", []):
            caller_id = local_map.get(call.get("caller", ""))
            if not caller_id:
                continue
            raw_callee = call.get("callee", "")
            short_callee = raw_callee.split(".")[-1]
            if short_callee in local_map:
                target_id = local_map[short_callee]
                res = "intra_file"
            elif short_callee in global_fn_index:
                target_id = global_fn_index[short_callee]
                res = "cross_file"
            else:
                continue

            if caller_id != target_id:
                edge_counter += 1
                edges.append(CallGraphEdge(
                    id=f"ce-{edge_counter}",
                    source=caller_id,
                    target=target_id,
                    line=call.get("line", 0),
                    resolution=res,
                ))

    return CallGraphOut(
        nodes=nodes[:150],
        edges=edges[:300],
        limitations=[
            "Dynamic dispatch, polymorphism, and monkey-patched methods cannot be resolved statically.",
            "Higher-order callbacks, reflection, and eval/exec invocations are excluded from static call edges.",
            "Cross-file name collisions resolve to the first matching symbol in lexical project order.",
        ],
    )
