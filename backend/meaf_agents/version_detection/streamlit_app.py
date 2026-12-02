from __future__ import annotations
import sys
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parents[2]))
import json
import os
import shutil
import tempfile
from collections import Counter
from pathlib import Path
import streamlit as st
from meaf_agents.common.config import load_env, log_dir
from meaf_agents.version_detection.agent import run_investigation
from meaf_agents.version_detection.workspace import safe_extract
load_env()
st.set_page_config(page_title='Codebase Discovery', page_icon='🔎', layout='wide')
st.title('🔎 Codebase Discovery')
uploaded = st.file_uploader('Upload a workspace / repository ZIP', type=['zip'])
if uploaded is None:
    st.info('Upload a repository ZIP to discover its current technology stack.')
    st.stop()
if not st.button('🔎 Discover Current State', type='primary'):
    st.stop()
work_dir = Path(tempfile.mkdtemp(prefix='workspace-discovery-'))
zip_path = work_dir / uploaded.name
zip_path.write_bytes(uploaded.getvalue())
try:
    root, _ = safe_extract(zip_path)
    result = run_investigation(root=root, logs_dir=log_dir())
    st.json(json.loads(result.profile.model_dump_json()))
    st.markdown(result.detailed_report)
finally:
    shutil.rmtree(work_dir, ignore_errors=True)
