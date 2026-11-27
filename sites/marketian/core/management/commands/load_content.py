import json
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Experience, Project, Service, SiteProfile, Skill, Testimonial

CONTENT = Path(__file__).resolve().parent.parent.parent / "content"


class Command(BaseCommand):
    help = (
        "Fill the site with the owner's real content from core/content/portfolio.json "
        "(pulled from ainiloy.com by tools/pull_ainiloy.py). Tools and messages are never touched."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--replace", action="store_true",
            help="Overwrite the profile text and replace all services, projects, skills and experience, "
                 "and remove the testimonials (the source has none). Without it, only empty sections are filled.",
        )

    @transaction.atomic
    def handle(self, *args, replace=False, **options):
        data = json.loads((CONTENT / "portfolio.json").read_text(encoding="utf-8"))
        done = []

        profile = SiteProfile.load()
        if replace or not profile.short_bio or profile.name == "Your Name":
            for field, value in data["profile"].items():
                setattr(profile, field, value)
            profile.save()
            done.append("profile")

        if self.should_fill(Service, replace):
            for i, item in enumerate(data["services"]):
                Service.objects.create(order=i, **item)
            done.append(f"{len(data['services'])} services")

        if self.should_fill(Project, replace):
            for i, item in enumerate(data["projects"]):
                cover = item.pop("cover")
                project = Project.objects.create(order=i, **item)
                if cover:
                    with (CONTENT / "covers" / cover).open("rb") as image:
                        project.cover.save(cover, File(image), save=True)
            done.append(f"{len(data['projects'])} projects")

        if self.should_fill(Skill, replace):
            for i, item in enumerate(data["skills"]):
                Skill.objects.create(order=i, level=0, **item)  # 0: listed without a percentage
            done.append(f"{len(data['skills'])} skills")

        if self.should_fill(Experience, replace):
            for i, item in enumerate(data["experience"]):
                Experience.objects.create(order=i, **item)
            done.append(f"{len(data['experience'])} experience entries")

        if replace and Testimonial.objects.exists():
            Testimonial.objects.all().delete()
            done.append("testimonials removed")

        self.stdout.write(self.style.SUCCESS("Loaded: " + ", ".join(done) if done else "Nothing to do: every section already has content (use --replace)."))

    def should_fill(self, model, replace):
        if replace:
            for obj in model.objects.all():
                obj.delete()  # one by one, so a project's cover file goes too
        return not model.objects.exists()
