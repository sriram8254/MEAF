"""Offline stand-ins for Laya, Mistral, and public release sources."""
from __future__ import annotations
import io
import zipfile
from pathlib import Path
from typing import Any

class FakeLaya:

    def __init__(self, table: dict[str, dict[str, dict]] | None=None):
        self.table = table or {}
        self.calls: list[tuple[str, list[str]]] = []

    def available(self) -> bool:
        return True

    def predict(self, state: str, questions: dict[str, dict]) -> dict[str, dict]:
        self.calls.append((state, sorted(questions)))
        row = next((answers for needle, answers in self.table.items() if needle in state), {})
        return {qid: row.get(qid, {'route': 'review', 'abstain': True}) for qid in questions}

def sure(**answer: Any) -> dict:
    return {**answer, 'route': 'auto', 'abstain': False, 'prediction_set': [next(iter(answer.values()))]}

def unsure(**answer: Any) -> dict:
    return {**answer, 'route': 'review', 'abstain': False, 'prediction_set': ['a', 'b']}

class FakeRegistry:

    def __init__(self, pages: dict[str, Any]):
        self.pages = pages
        self.urls: list[str] = []

    def __call__(self, url: str) -> Any:
        self.urls.append(url)
        for needle, body in self.pages.items():
            if url.endswith(needle):
                return body
        raise RuntimeError('HTTP Error 404: Not Found')

def eol(*rows: tuple) -> dict:
    return {'result': {'releases': [{'name': line, 'latest': {'name': latest}, 'isLts': lts, 'isEol': ended} for line, latest, lts, ended in rows]}}

def pkg(*versions: str) -> dict:
    return {'versions': [{'versionKey': {'version': v}} for v in versions]}

def make_zip(path: Path, files: dict[str, str], *, order: list[str] | None=None) -> Path:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for name in order or list(files):
            z.writestr(name, files[name])
    path.write_bytes(buf.getvalue())
    return path
JAVA_EE = {'app/pom.xml': '<?xml version="1.0" encoding="UTF-8"?>\n<project xmlns="http://maven.apache.org/POM/4.0.0">\n<modelVersion>4.0.0</modelVersion>\n<groupId>sample</groupId><artifactId>trader</artifactId><version>1.0-SNAPSHOT</version><packaging>pom</packaging>\n<properties><maven.compiler.source>1.8</maven.compiler.source><javaee.version>7.0</javaee.version></properties>\n<modules><module>web</module></modules>\n<dependencyManagement><dependencies>\n<dependency><groupId>javax</groupId><artifactId>javaee-api</artifactId><version>${javaee.version}</version><scope>provided</scope></dependency>\n</dependencies></dependencyManagement>\n</project>', 'app/web/pom.xml': '<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion>\n<parent><groupId>sample</groupId><artifactId>trader</artifactId><version>1.0-SNAPSHOT</version></parent>\n<artifactId>trader-web</artifactId><packaging>war</packaging>\n<dependencies>\n<dependency><groupId>javax</groupId><artifactId>javaee-api</artifactId></dependency>\n<dependency><groupId>javax.jms</groupId><artifactId>javax.jms-api</artifactId><version>2.0</version></dependency>\n<dependency><groupId>javax.validation</groupId><artifactId>validation-api</artifactId><version>1.1.0.Final</version></dependency>\n<dependency><groupId>com.google.guava</groupId><artifactId>guava</artifactId><version>20.0</version></dependency>\n<dependency><groupId>junit</groupId><artifactId>junit</artifactId><version>4.12</version><scope>test</scope></dependency>\n</dependencies>\n</project>', 'app/web/src/main/webapp/WEB-INF/web.xml': '<?xml version="1.0"?><web-app version="3.1"/>', 'app/web/src/main/resources/META-INF/persistence.xml': '<persistence version="2.1"/>', 'app/web/src/main/liberty/config/server.xml': '<server><featureManager><feature>javaee-7.0</feature><feature>websocket-1.1</feature></featureManager></server>', 'app/web/src/main/java/a/Trade.java': 'class Trade {}'}
PYTHON_DJANGO = {'pyproject.toml': '[project]\nname = "shop"\nrequires-python = ">=3.8"\ndependencies = ["Django>=2.2,<3", "requests==2.22.0", "left-pad-py==1.0.0"]\n[project.optional-dependencies]\ntest = ["pytest>=5.4"]\n', 'shop/app.py': "print('x')"}
NODE_REACT = {'package.json': '{"name": "storefront", "engines": {"node": ">=14.17"},\n"dependencies": {"react": "^16.14.0", "react-dom": "^16.14.0", "lodash": "^3.10.1"},\n"devDependencies": {"jest": "^24.9.0", "typescript": "~4.1.2"}}', 'src/index.tsx': 'export {}'}
DOTNET = {'Shop/Shop.csproj': '<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup><TargetFramework>netcoreapp3.1</TargetFramework></PropertyGroup>\n<ItemGroup><PackageReference Include="Newtonsoft.Json" Version="12.0.3" /></ItemGroup></Project>', 'Shop/Program.cs': 'class P {}', 'global.json': '{"sdk": {"version": "3.1.426"}}'}
GO = {'go.mod': 'module example.com/svc\n\ngo 1.16\n\nrequire (\n\tgithub.com/gin-gonic/gin v1.6.3\n\tgolang.org/x/text v0.3.0 // indirect\n)\n', 'main.go': 'package main'}
REGISTRY_PAGES = {'/products/python': eol(('3.8', '3.8.20', False, True), ('3.11', '3.11.9', False, False), ('3.12', '3.12.6', False, False)), '/products/django': eol(('2.2', '2.2.28', True, True), ('4.2', '4.2.16', True, False), ('5.1', '5.1.1', False, False)), '/products/nodejs': eol(('14', '14.21.3', True, True), ('20', '20.17.0', True, False), ('22', '22.9.0', True, False), ('23', '23.0.0', False, False)), '/products/react': eol(('16', '16.14.0', False, True), ('18', '18.3.1', False, False), ('19', '19.0.0', False, False)), '/products/dotnet': eol(('3.1', '3.1.32', True, True), ('8.0', '8.0.8', True, False), ('9.0', '9.0.0', False, False)), '/products/go': eol(('1.16', '1.16.15', False, True), ('1.22', '1.22.7', False, False), ('1.23', '1.23.1', False, False)), '/v1/products': {'result': [{'name': 'typescript', 'label': 'TypeScript', 'aliases': []}]}, '/NPM/packages/lodash': pkg('3.10.1', '4.17.21', '5.0.0-beta.1'), '/NPM/packages/jest': pkg('24.9.0', '29.7.0'), '/PYPI/packages/requests': pkg('2.22.0', '2.32.3'), '/PYPI/packages/left-pad-py': pkg('1.0.0', '3.0.0'), '/PYPI/packages/pytest': pkg('5.4.3', '8.3.3'), '/MAVEN/packages/com.google.guava%3Aguava': pkg('20.0', '33.3.0-jre'), '/NUGET/packages/Newtonsoft.Json': pkg('12.0.3', '13.0.3'), '/GO/packages/github.com%2Fgin-gonic%2Fgin': pkg('v1.6.3', 'v1.10.0')}
