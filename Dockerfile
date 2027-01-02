FROM node:22-alpine AS frontend

WORKDIR /app

ARG FULTONS_BUILD_COMMIT=unknown
ENV VITE_FULTONS_BUILD_COMMIT="${FULTONS_BUILD_COMMIT}"

COPY package.json package-lock.json ./
RUN npm ci

COPY index.html postcss.config.js tailwind.config.ts tsconfig.json vite.config.ts ./
COPY public ./public
COPY src ./src
RUN npm run build

FROM python:3.12-alpine

WORKDIR /app

ARG FULTONS_BUILD_COMMIT=unknown

RUN apk upgrade --no-cache \
  && apk add --no-cache tzdata \
  && adduser -D -u 1000 appuser

LABEL org.opencontainers.image.revision="${FULTONS_BUILD_COMMIT}" \
      org.opencontainers.image.source="https://github.com/Steveystyles/Fulton-Web-App.git"

COPY --chown=appuser:appuser server.py daily_quiz.py quiz_evidence.py env_config.py safe_http.py wordle_game.py ./
COPY --chown=appuser:appuser playability.py ./
COPY --chown=appuser:appuser daily_challenge.py daily_challenge_bank.py ./
COPY --chown=appuser:appuser tools/football_achievements.py tools/football_archive.py tools/football_publication.py tools/player_archive.py tools/scottish_records.py ./tools/
COPY --chown=appuser:appuser tools/young_world_cup_pool.py tools/champions_final_scorers_pool.py tools/source_list_drafting.py tools/discover_football_lists.py tools/maintain_list_research.py tools/review_list_evidence.py tools/review_list_research.py tools/resolve_list_research.py tools/trial_list_discovery.py tools/research_list_evidence.py ./tools/
COPY --chown=appuser:appuser tools/draft_daily_challenge.py tools/football_results.py tools/football_facts.py tools/general_records.py tools/maintain_challenge_bank.py tools/challenge_difficulty.py tools/reassess_challenge_difficulty.py tools/reassess_builtin_bank.py tools/review_builtin_difficulty.py tools/preview_builtin_difficulty.py tools/activate_builtin_difficulty.py tools/single_football_records.py tools/discover_football_facts.py tools/discovery_evidence.py tools/search_football_sources.py tools/review_discovery_candidate.py tools/maintain_discovery_bank.py tools/resolve_discovery.py ./tools/
COPY --chown=appuser:appuser quiz_board.py ./
COPY --chown=appuser:appuser games ./games
COPY --chown=appuser:appuser tools/__init__.py tools/build_quiz_learning_profile.py tools/evaluate_quiz_candidate_pipeline.py tools/refresh_quiz_learning_profile.py ./tools/
COPY --chown=appuser:appuser deploy/backup_manager.py ./deploy/
COPY --chown=appuser:appuser deploy/name-as-many.json ./deploy/
COPY --chown=appuser:appuser --from=frontend /app/dist ./dist

ENV FULTONS_HOST=0.0.0.0
ENV FULTONS_PORT=3000
ENV FULTONS_TIMEZONE=Europe/London
ENV FULTONS_COOKIE_SECURE=1
ENV FULTONS_SEED_DEMO_USERS=0
ENV FULTONS_BUILD_COMMIT="${FULTONS_BUILD_COMMIT}"
ENV PYTHONDONTWRITEBYTECODE=1

EXPOSE 3000
VOLUME ["/app/data"]

USER appuser

CMD ["python", "-u", "server.py"]
