"""Idempotent management command to seed/import Nepal Provinces, Districts, and Municipalities.

Built-in verified baseline includes:
- All 7 Provinces of Nepal
- All 77 official Districts of Nepal
- All 6 Metropolitan Cities & 11 Sub-Metropolitan Cities

Pass `--file /path/to/nepal_753_local_levels.json` to import the complete 753 local levels
from an official verified dataset without fabricating records.
"""
from __future__ import annotations

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify

from apps.locations.models import District, Municipality, MunicipalityType, Province

NEPAL_PROVINCES_AND_DISTRICTS: list[tuple[int, str, list[str]]] = [
    (
        1,
        "Koshi",
        [
            "Bhojpur", "Dhankuta", "Ilam", "Jhapa", "Khotang", "Morang", "Okhaldhunga",
            "Panchthar", "Sankhuwasabha", "Solukhumbu", "Sunsari", "Taplejung", "Terhathum", "Udayapur",
        ],
    ),
    (
        2,
        "Madhesh",
        [
            "Bara", "Dhanusha", "Mahottari", "Parsa", "Rautahat", "Saptari", "Sarlahi", "Siraha",
        ],
    ),
    (
        3,
        "Bagmati",
        [
            "Bhaktapur", "Chitwan", "Dhading", "Dolakha", "Kathmandu", "Kavrepalanchok", "Lalitpur",
            "Makwanpur", "Nuwakot", "Ramechhap", "Rasuwa", "Sindhuli", "Sindhupalchok",
        ],
    ),
    (
        4,
        "Gandaki",
        [
            "Baglung", "Gorkha", "Kaski", "Lamjung", "Manang", "Mustang", "Myagdi",
            "Nawalpur", "Parbat", "Syangja", "Tanahun",
        ],
    ),
    (
        5,
        "Lumbini",
        [
            "Arghakhanchi", "Banke", "Bardiya", "Dang", "Eastern Rukum", "Gulmi", "Kapilvastu",
            "Palpa", "Parasi", "Pyuthan", "Rolpa", "Rupandehi",
        ],
    ),
    (
        6,
        "Karnali",
        [
            "Dailekh", "Dolpa", "Humla", "Jajarkot", "Jumla", "Kalikot", "Mugu",
            "Salyan", "Surkhet", "Western Rukum",
        ],
    ),
    (
        7,
        "Sudurpashchim",
        [
            "Achham", "Baitadi", "Bajhang", "Bajura", "Dadeldhura", "Darchula", "Doti",
            "Kailali", "Kanchanpur",
        ],
    ),
]

MAJOR_URBAN_MUNICIPALITIES: list[tuple[str, str, str]] = [
    # 6 Metropolitan Cities
    ("Kathmandu", "Kathmandu Metropolitan City", MunicipalityType.METROPOLITAN),
    ("Lalitpur", "Lalitpur Metropolitan City", MunicipalityType.METROPOLITAN),
    ("Kaski", "Pokhara Metropolitan City", MunicipalityType.METROPOLITAN),
    ("Chitwan", "Bharatpur Metropolitan City", MunicipalityType.METROPOLITAN),
    ("Morang", "Biratnagar Metropolitan City", MunicipalityType.METROPOLITAN),
    ("Parsa", "Birgunj Metropolitan City", MunicipalityType.METROPOLITAN),
    # 11 Sub-Metropolitan Cities
    ("Sunsari", "Dharan Sub-Metropolitan City", MunicipalityType.SUB_METROPOLITAN),
    ("Sunsari", "Itahari Sub-Metropolitan City", MunicipalityType.SUB_METROPOLITAN),
    ("Dhanusha", "Janakpurdham Sub-Metropolitan City", MunicipalityType.SUB_METROPOLITAN),
    ("Bara", "Kalaiya Sub-Metropolitan City", MunicipalityType.SUB_METROPOLITAN),
    ("Bara", "Jitpur Simara Sub-Metropolitan City", MunicipalityType.SUB_METROPOLITAN),
    ("Makwanpur", "Hetauda Sub-Metropolitan City", MunicipalityType.SUB_METROPOLITAN),
    ("Rupandehi", "Butwal Sub-Metropolitan City", MunicipalityType.SUB_METROPOLITAN),
    ("Dang", "Ghorahi Sub-Metropolitan City", MunicipalityType.SUB_METROPOLITAN),
    ("Dang", "Tulsipur Sub-Metropolitan City", MunicipalityType.SUB_METROPOLITAN),
    ("Banke", "Nepalgunj Sub-Metropolitan City", MunicipalityType.SUB_METROPOLITAN),
    ("Kailali", "Dhangadhi Sub-Metropolitan City", MunicipalityType.SUB_METROPOLITAN),
]


class Command(BaseCommand):
    help = "Idempotently seed Nepal provinces, districts, and municipalities (supports --file JSON import)."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--file",
            type=str,
            default="",
            help="Optional path to a verified JSON file containing provinces, districts, and 753 municipalities.",
        )

    @transaction.atomic
    def handle(self, *args, **options) -> None:
        json_path = (options.get("file") or "").strip()
        if json_path:
            self._import_from_json(Path(json_path))
            return

        district_map: dict[str, District] = {}
        for code, prov_name, districts in NEPAL_PROVINCES_AND_DISTRICTS:
            province, _ = Province.objects.update_or_create(
                code=code,
                defaults={"name": prov_name, "slug": slugify(prov_name)},
            )
            for dist_name in districts:
                district, _ = District.objects.update_or_create(
                    slug=slugify(dist_name),
                    defaults={"name": dist_name, "province": province},
                )
                district_map[dist_name] = district

        for dist_name, muni_name, muni_type in MAJOR_URBAN_MUNICIPALITIES:
            district = district_map[dist_name]
            Municipality.objects.update_or_create(
                district=district,
                slug=slugify(muni_name),
                defaults={"name": muni_name, "municipality_type": muni_type},
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {Province.objects.count()} provinces, {District.objects.count()} districts, "
                f"and {Municipality.objects.count()} municipalities (baseline urban set; pass --file for full 753)."
            )
        )

    def _import_from_json(self, path: Path) -> None:
        if not path.is_file():
            raise CommandError(f"Location dataset file not found: {path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CommandError(f"Invalid JSON dataset: {exc}") from exc

        provinces = payload.get("provinces", [])
        if not isinstance(provinces, list) or not provinces:
            raise CommandError("JSON dataset must contain a non-empty 'provinces' list.")

        for p_item in provinces:
            province, _ = Province.objects.update_or_create(
                code=int(p_item["code"]),
                defaults={"name": p_item["name"].strip(), "slug": slugify(p_item["name"])},
            )
            for d_item in p_item.get("districts", []):
                district, _ = District.objects.update_or_create(
                    slug=slugify(d_item["name"]),
                    defaults={"name": d_item["name"].strip(), "province": province},
                )
                for m_item in d_item.get("municipalities", []):
                    muni_type = m_item.get("municipality_type", MunicipalityType.MUNICIPALITY)
                    if muni_type not in MunicipalityType.values:
                        raise CommandError(f"Invalid municipality_type: {muni_type}")
                    Municipality.objects.update_or_create(
                        district=district,
                        slug=slugify(m_item["name"]),
                        defaults={
                            "name": m_item["name"].strip(),
                            "municipality_type": muni_type,
                            "latitude": m_item.get("latitude"),
                            "longitude": m_item.get("longitude"),
                        },
                    )

        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {Province.objects.count()} provinces, {District.objects.count()} districts, "
                f"and {Municipality.objects.count()} municipalities from {path}."
            )
        )

