from fastapi import FastAPI


def register(app: FastAPI) -> None:
    from . import directions, jobs, projects, resources, stories, system

    app.include_router(system.router)
    app.include_router(directions.router)
    app.include_router(jobs.router)
    app.include_router(stories.router)
    app.include_router(projects.router)
    app.include_router(resources.router)
