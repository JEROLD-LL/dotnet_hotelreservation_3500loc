"""Application analysis result schema for application_metadata.json."""

from __future__ import annotations

from typing import Dict, List, Union

from pydantic import BaseModel, Field


class LayerAnalysis(BaseModel):
    """Analysis of a specific architectural layer."""

    layer_name: Union[str, None] = Field(
        description="Name of the architectural layer (e.g., presentation, business, data, service)"
    )
    file_count: Union[int, None] = Field(description="Number of files in this layer")
    components: Union[List[str], None] = Field(
        default_factory=list, description="Components belonging to this layer"
    )
    patterns: Union[List[str], None] = Field(
        default_factory=list, description="Design patterns used in this layer"
    )


class ArchitecturalPatterns(BaseModel):
    """Analysis of architectural patterns and structure."""

    primary_architecture: Union[str, None] = Field(
        description="Primary architectural style of the application"
    )
    layer_analysis: List[LayerAnalysis] = Field(
        description="Analysis of each architectural layer (presentation, business, data, service)"
    )
    architectural_style: Union[str, None] = Field(
        description="Overall architectural style and approach"
    )
    compliance_score: Union[int, None] = Field(
        description="Architecture compliance score (1-10)"
    )
    dependency_flow: Union[str, None] = Field(
        description="Direction and nature of dependencies between layers"
    )


class DesignPattern(BaseModel):
    """Individual design pattern implementation."""

    pattern_name: Union[str, None] = Field(description="Name of the design pattern")
    pattern_type: Union[str, None] = Field(description="Category of the design pattern")
    implementation_files: Union[List[str], None] = Field(
        default_factory=list, description="Files implementing this pattern"
    )
    description: Union[str, None] = Field(
        description="Description of how the pattern is implemented"
    )


class DesignPatterns(BaseModel):
    """Analysis of design patterns used in the application."""

    identified_patterns: List[DesignPattern] = Field(
        default_factory=list, description="List of identified design patterns"
    )
    pattern_coverage: Union[str, None] = Field(
        description="Overall pattern coverage assessment"
    )
    pattern_consistency: Union[int, None] = Field(
        description="Pattern implementation consistency score (1-10)"
    )


class LanguageUsage(BaseModel):
    """Programming language usage statistics."""

    language: Union[str, None] = Field(description="Programming language name")
    language_type: Union[str, None] = Field(
        description="Type of Language ex: frontend, backend, database, etc"
    )
    file_count: Union[int, None] = Field(description="Number of files using this language")
    percentage: Union[float, None] = Field(
        description="Percentage of total files using this language"
    )


class TechnologyStack(BaseModel):
    """Analysis of technology stack and integration."""

    languages: List[LanguageUsage] = Field(
        default_factory=list, description="Programming languages used"
    )
    frameworks: Union[List[str], None] = Field(
        default_factory=list, description="Frameworks and libraries identified"
    )
    integration_points: Union[List[str], None] = Field(
        default_factory=list, description="External integration points"
    )
    technology_cohesion: Union[int, None] = Field(
        description="Technology stack cohesion score (1-10)"
    )


class Component(BaseModel):
    """Individual component analysis."""

    name: Union[str, None] = Field(description="Component name")
    type: Union[str, None] = Field(
        description="Type of component (e.g., service, module, library)"
    )
    responsibility: Union[str, None] = Field(
        description="Primary responsibility of the component"
    )
    dependencies: Union[List[str], None] = Field(
        default_factory=list, description="Other components this depends on"
    )
    interfaces: Union[List[str], None] = Field(
        default_factory=list, description="Interfaces exposed by this component"
    )


class ComponentArchitecture(BaseModel):
    """Analysis of component architecture and relationships."""

    components: List[Component] = Field(
        default_factory=list, description="List of application components"
    )
    coupling_analysis: Union[str, None] = Field(
        description="Analysis of coupling between components"
    )
    cohesion_score: Union[int, None] = Field(
        description="Component cohesion score (1-10)"
    )


class BusinessDomain(BaseModel):
    """Individual business domain analysis."""

    domain_name: Union[str, None] = Field(description="Name of the business domain")
    subdomains: Union[List[str], None] = Field(
        default_factory=list, description="Subdomains within this domain"
    )
    business_capabilities: Union[List[str], None] = Field(
        default_factory=list, description="Business capabilities in this domain"
    )
    components: Union[List[str], None] = Field(
        default_factory=list, description="Technical components supporting this domain"
    )


class BusinessDomainModeling(BaseModel):
    """Analysis of business domain modeling and structure."""

    domains: List[BusinessDomain] = Field(
        default_factory=list, description="Identified business domains"
    )
    business_rules: Union[List[str], None] = Field(
        default_factory=list, description="Business rules implemented"
    )
    domain_boundaries: Union[List[str], None] = Field(
        default_factory=list, description="Domain boundaries and context separation"
    )


class MajorComponent(BaseModel):
    """Major component in the application mindmap."""

    name: Union[str, None] = Field(description="Component name")
    sub_components: Union[List[str], None] = Field(
        default_factory=list, description="Sub-components within this major component"
    )
    files: Union[List[str], None] = Field(
        default_factory=list, description="Files associated with this component"
    )
    business_function: Union[str, None] = Field(
        description="Primary business function of this component"
    )


class ApplicationStructure(BaseModel):
    """Hierarchical structure of the application."""

    major_components: List[MajorComponent] = Field(
        default_factory=list, description="Major functional components"
    )


class ApplicationMindmap(BaseModel):
    """Hierarchical mindmap representation of the application."""

    mindmap: Union[str, None] = Field(
        description="Mindmap representation of the application structure (Mermaid code)"
    )
    structure: ApplicationStructure = Field(
        description="Application structure hierarchy"
    )


class BusinessUseCase(BaseModel):
    """High-level business use case."""

    use_case_name: Union[str, None] = Field(description="Name of the business use case")
    description: Union[str, None] = Field(description="Detailed description of the use case")
    involved_components: Union[List[str], None] = Field(
        default_factory=list, description="Components involved in this use case"
    )
    business_value: Union[str, None] = Field(
        description="Business value delivered by this use case"
    )
    user_journey: Union[List[str], None] = Field(
        default_factory=list, description="Steps in the user journey for this use case"
    )


class FlowDiagrams(BaseModel):
    """Mermaid flow diagrams for visual representation."""

    system_architecture: Union[str, None] = Field(
        description="System architecture flow diagram (Mermaid code)"
    )
    data_flow: Union[list[str], None] = Field(
        description="Data flow diagram (Mermaid code)"
    )
    component_dependencies: Union[str, None] = Field(
        description="Component dependency flow diagram (Mermaid code)"
    )
    business_process: Union[List[str], None] = Field(
        description="Business process flow diagram (Mermaid code)"
    )
    integration_flow: Union[List[str], None] = Field(
        description="Integration flow diagram (Mermaid code)"
    )


class APIContract(BaseModel):
    path: str = Field(..., description="API endpoint path")
    method: Union[str, List[str]] = Field(..., description="HTTP method(s) supported")
    description: str = Field(..., description="Description of the endpoint functionality")


class FileMetadata(BaseModel):
    filename: str = Field(..., description="Filename for the individual file-level metadata")
    type: str = Field(..., description="File type or category (e.g., model, controller, view)")
    description: str = Field(
        ..., description="Description of what the file metadata contains"
    )


class ApplicationAnalysisResult(BaseModel):
    """Comprehensive application analysis result schema."""

    application_name: Union[str, None] = Field(
        description="Name of the application being analyzed"
    )
    description: Union[str, None] = Field(description="Brief description of the application")
    files: List[FileMetadata] = Field(
        ..., description="Metadata files associated with different parts of the app"
    )
    api_contracts: List[APIContract] = Field(
        ..., description="Exposed API contracts and usage"
    )
    business_objectives: List[str] = Field(
        ..., description="Primary business goals and capabilities"
    )
    business_context: Union[str, None] = Field(
        description="Business context and purpose of the application"
    )
    integration_points: List[str] = Field(
        ..., description="External systems and internal integration mechanisms"
    )
    architectural_patterns: ArchitecturalPatterns = Field(
        description="Analysis of architectural patterns, layer distribution, and compliance"
    )
    design_patterns: DesignPatterns = Field(
        description="Identified design patterns and their implementation consistency"
    )
    technology_stack: TechnologyStack = Field(
        description="Technology ecosystem analysis including languages, frameworks, and integration"
    )
    component_architecture: ComponentArchitecture = Field(
        description="Component structure, dependencies, and architectural relationships"
    )
    business_domain: BusinessDomainModeling = Field(
        description="Business domain modeling, capabilities, and domain boundaries"
    )
    application_mindmap: ApplicationMindmap = Field(
        description="Hierarchical application structure and component organization"
    )
    business_use_cases: List[BusinessUseCase] = Field(
        default_factory=list,
        description="High-level business use cases and user journeys",
    )
    flow_diagrams: FlowDiagrams = Field(
        description="Mermaid flow diagrams for visual representation of system architecture"
    )
