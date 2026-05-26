--
-- PostgreSQL database dump
--

\restrict eoUMXr39E4v1rouaOHpQWKhHkSpMiNZnfaSFQdfT08vFvnxUwq4Y67c82WZxzfX

-- Dumped from database version 16.14
-- Dumped by pg_dump version 16.14

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

ALTER TABLE ONLY public.questions DROP CONSTRAINT questions_bank_id_fkey;
ALTER TABLE ONLY public.knowledge_supplements DROP CONSTRAINT knowledge_supplements_user_id_fkey;
ALTER TABLE ONLY public.knowledge_supplements DROP CONSTRAINT knowledge_supplements_reviewer_id_fkey;
ALTER TABLE ONLY public.knowledge_supplements DROP CONSTRAINT knowledge_supplements_question_id_fkey;
ALTER TABLE ONLY public.exams DROP CONSTRAINT exams_creator_id_fkey;
ALTER TABLE ONLY public.exams DROP CONSTRAINT exams_bank_id_fkey;
ALTER TABLE ONLY public.exam_sections DROP CONSTRAINT exam_sections_exam_id_fkey;
DROP INDEX public.ix_wrongs_user_id;
DROP INDEX public.ix_wrongs_id;
DROP INDEX public.ix_users_username;
DROP INDEX public.ix_users_id;
DROP INDEX public.ix_questions_id;
DROP INDEX public.ix_questions_bank_id;
DROP INDEX public.ix_question_banks_id;
DROP INDEX public.ix_password_reset_requests_username;
DROP INDEX public.ix_password_reset_requests_id;
DROP INDEX public.ix_knowledge_supplements_user_id;
DROP INDEX public.ix_knowledge_supplements_question_id;
DROP INDEX public.ix_knowledge_supplements_id;
DROP INDEX public.ix_exams_id;
DROP INDEX public.ix_exams_bank_id;
DROP INDEX public.ix_exam_sections_id;
DROP INDEX public.ix_attempts_user_id;
DROP INDEX public.ix_attempts_id;
DROP INDEX public.ix_attempts_exam_id;
ALTER TABLE ONLY public.wrongs DROP CONSTRAINT wrongs_pkey;
ALTER TABLE ONLY public.users DROP CONSTRAINT users_username_key;
ALTER TABLE ONLY public.users DROP CONSTRAINT users_pkey;
ALTER TABLE ONLY public.questions DROP CONSTRAINT questions_pkey;
ALTER TABLE ONLY public.question_banks DROP CONSTRAINT question_banks_pkey;
ALTER TABLE ONLY public.password_reset_requests DROP CONSTRAINT password_reset_requests_pkey;
ALTER TABLE ONLY public.knowledge_supplements DROP CONSTRAINT knowledge_supplements_pkey;
ALTER TABLE ONLY public.exams DROP CONSTRAINT exams_pkey;
ALTER TABLE ONLY public.exam_sections DROP CONSTRAINT exam_sections_pkey;
ALTER TABLE ONLY public.attempts DROP CONSTRAINT attempts_pkey;
ALTER TABLE ONLY public.alembic_version DROP CONSTRAINT alembic_version_pkc;
ALTER TABLE public.wrongs ALTER COLUMN id DROP DEFAULT;
ALTER TABLE public.users ALTER COLUMN id DROP DEFAULT;
ALTER TABLE public.questions ALTER COLUMN id DROP DEFAULT;
ALTER TABLE public.question_banks ALTER COLUMN id DROP DEFAULT;
ALTER TABLE public.password_reset_requests ALTER COLUMN id DROP DEFAULT;
ALTER TABLE public.knowledge_supplements ALTER COLUMN id DROP DEFAULT;
ALTER TABLE public.exams ALTER COLUMN id DROP DEFAULT;
ALTER TABLE public.exam_sections ALTER COLUMN id DROP DEFAULT;
ALTER TABLE public.attempts ALTER COLUMN id DROP DEFAULT;
DROP SEQUENCE public.wrongs_id_seq;
DROP TABLE public.wrongs;
DROP SEQUENCE public.users_id_seq;
DROP TABLE public.users;
DROP SEQUENCE public.questions_id_seq;
DROP TABLE public.questions;
DROP SEQUENCE public.question_banks_id_seq;
DROP TABLE public.question_banks;
DROP SEQUENCE public.password_reset_requests_id_seq;
DROP TABLE public.password_reset_requests;
DROP SEQUENCE public.knowledge_supplements_id_seq;
DROP TABLE public.knowledge_supplements;
DROP SEQUENCE public.exams_id_seq;
DROP TABLE public.exams;
DROP SEQUENCE public.exam_sections_id_seq;
DROP TABLE public.exam_sections;
DROP SEQUENCE public.attempts_id_seq;
DROP TABLE public.attempts;
DROP TABLE public.alembic_version;
SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


ALTER TABLE public.alembic_version OWNER TO postgres;

--
-- Name: attempts; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.attempts (
    id integer NOT NULL,
    user_id integer NOT NULL,
    exam_id integer NOT NULL,
    answers json NOT NULL,
    score integer DEFAULT 0,
    "timestamp" timestamp with time zone DEFAULT now()
);


ALTER TABLE public.attempts OWNER TO postgres;

--
-- Name: attempts_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.attempts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.attempts_id_seq OWNER TO postgres;

--
-- Name: attempts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.attempts_id_seq OWNED BY public.attempts.id;


--
-- Name: exam_sections; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.exam_sections (
    id integer NOT NULL,
    exam_id integer NOT NULL,
    question_type character varying(20) NOT NULL,
    question_count integer NOT NULL,
    score_per_question integer NOT NULL
);


ALTER TABLE public.exam_sections OWNER TO postgres;

--
-- Name: exam_sections_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.exam_sections_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.exam_sections_id_seq OWNER TO postgres;

--
-- Name: exam_sections_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.exam_sections_id_seq OWNED BY public.exam_sections.id;


--
-- Name: exams; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.exams (
    id integer NOT NULL,
    name character varying(100) NOT NULL,
    question_ids json NOT NULL,
    duration_minutes integer DEFAULT 30,
    creator_id integer,
    bank_id integer,
    create_time timestamp with time zone DEFAULT now(),
    visibility character varying(20) DEFAULT 'private'::character varying
);


ALTER TABLE public.exams OWNER TO postgres;

--
-- Name: exams_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.exams_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.exams_id_seq OWNER TO postgres;

--
-- Name: exams_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.exams_id_seq OWNED BY public.exams.id;


--
-- Name: knowledge_supplements; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.knowledge_supplements (
    id integer NOT NULL,
    question_id integer NOT NULL,
    user_id integer NOT NULL,
    content text NOT NULL,
    status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    reviewed_at timestamp with time zone,
    reviewer_id integer
);


ALTER TABLE public.knowledge_supplements OWNER TO postgres;

--
-- Name: knowledge_supplements_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.knowledge_supplements_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.knowledge_supplements_id_seq OWNER TO postgres;

--
-- Name: knowledge_supplements_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.knowledge_supplements_id_seq OWNED BY public.knowledge_supplements.id;


--
-- Name: password_reset_requests; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.password_reset_requests (
    id integer NOT NULL,
    username character varying(50) NOT NULL,
    status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    reviewed_at timestamp with time zone
);


ALTER TABLE public.password_reset_requests OWNER TO postgres;

--
-- Name: password_reset_requests_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.password_reset_requests_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.password_reset_requests_id_seq OWNER TO postgres;

--
-- Name: password_reset_requests_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.password_reset_requests_id_seq OWNED BY public.password_reset_requests.id;


--
-- Name: question_banks; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.question_banks (
    id integer NOT NULL,
    name character varying(100) NOT NULL,
    description character varying(500) DEFAULT ''::character varying,
    source_config json,
    create_time timestamp with time zone DEFAULT now()
);


ALTER TABLE public.question_banks OWNER TO postgres;

--
-- Name: question_banks_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.question_banks_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.question_banks_id_seq OWNER TO postgres;

--
-- Name: question_banks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.question_banks_id_seq OWNED BY public.question_banks.id;


--
-- Name: questions; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.questions (
    id integer NOT NULL,
    type character varying(20) NOT NULL,
    content text NOT NULL,
    options json,
    answer text NOT NULL,
    score integer DEFAULT 1,
    tags json DEFAULT '[]'::json,
    difficulty integer DEFAULT 1,
    bank_id integer,
    explanation text
);


ALTER TABLE public.questions OWNER TO postgres;

--
-- Name: questions_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.questions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.questions_id_seq OWNER TO postgres;

--
-- Name: questions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.questions_id_seq OWNED BY public.questions.id;


--
-- Name: users; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.users (
    id integer NOT NULL,
    username character varying(50) NOT NULL,
    password_hash character varying(128) NOT NULL,
    role character varying(20) DEFAULT 'user'::character varying,
    create_time timestamp with time zone DEFAULT now()
);


ALTER TABLE public.users OWNER TO postgres;

--
-- Name: users_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.users_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.users_id_seq OWNER TO postgres;

--
-- Name: users_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.users_id_seq OWNED BY public.users.id;


--
-- Name: wrongs; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.wrongs (
    id integer NOT NULL,
    user_id integer NOT NULL,
    question_id integer NOT NULL,
    last_attempt timestamp with time zone DEFAULT now(),
    wrong_count integer DEFAULT 1,
    streak integer DEFAULT 0,
    mastered boolean DEFAULT false
);


ALTER TABLE public.wrongs OWNER TO postgres;

--
-- Name: wrongs_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

CREATE SEQUENCE public.wrongs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


ALTER SEQUENCE public.wrongs_id_seq OWNER TO postgres;

--
-- Name: wrongs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: postgres
--

ALTER SEQUENCE public.wrongs_id_seq OWNED BY public.wrongs.id;


--
-- Name: attempts id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.attempts ALTER COLUMN id SET DEFAULT nextval('public.attempts_id_seq'::regclass);


--
-- Name: exam_sections id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.exam_sections ALTER COLUMN id SET DEFAULT nextval('public.exam_sections_id_seq'::regclass);


--
-- Name: exams id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.exams ALTER COLUMN id SET DEFAULT nextval('public.exams_id_seq'::regclass);


--
-- Name: knowledge_supplements id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.knowledge_supplements ALTER COLUMN id SET DEFAULT nextval('public.knowledge_supplements_id_seq'::regclass);


--
-- Name: password_reset_requests id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.password_reset_requests ALTER COLUMN id SET DEFAULT nextval('public.password_reset_requests_id_seq'::regclass);


--
-- Name: question_banks id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.question_banks ALTER COLUMN id SET DEFAULT nextval('public.question_banks_id_seq'::regclass);


--
-- Name: questions id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.questions ALTER COLUMN id SET DEFAULT nextval('public.questions_id_seq'::regclass);


--
-- Name: users id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);


--
-- Name: wrongs id; Type: DEFAULT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.wrongs ALTER COLUMN id SET DEFAULT nextval('public.wrongs_id_seq'::regclass);


--
-- Data for Name: alembic_version; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.alembic_version (version_num) FROM stdin;
008
\.


--
-- Data for Name: attempts; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.attempts (id, user_id, exam_id, answers, score, "timestamp") FROM stdin;
1	1	1	{"2": "2"}	100	2026-05-25 01:41:30.489935+00
2	1	2	{"2": "2"}	100	2026-05-25 01:51:55.111069+00
\.


--
-- Data for Name: exam_sections; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.exam_sections (id, exam_id, question_type, question_count, score_per_question) FROM stdin;
1	1	single	1	100
2	2	single	1	100
\.


--
-- Data for Name: exams; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.exams (id, name, question_ids, duration_minutes, creator_id, bank_id, create_time, visibility) FROM stdin;
2	S_test	[]	30	1	1	2026-05-25 01:51:55.071402+00	official
1	TestExam	[]	30	1	1	2026-05-25 01:41:30.435146+00	private
\.


--
-- Data for Name: knowledge_supplements; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.knowledge_supplements (id, question_id, user_id, content, status, created_at, reviewed_at, reviewer_id) FROM stdin;
1	2	1	1+1 is basic addition	approved	2026-05-25 01:51:55.1473+00	2026-05-25 01:51:55.210495+00	1
2	1	1	真的假的	approved	2026-05-25 01:52:25.191188+00	2026-05-25 01:52:33.904574+00	1
\.


--
-- Data for Name: password_reset_requests; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.password_reset_requests (id, username, status, created_at, reviewed_at) FROM stdin;
\.


--
-- Data for Name: question_banks; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.question_banks (id, name, description, source_config, create_time) FROM stdin;
1	默认题库	系统自动创建的默认题库	\N	2026-05-25 00:45:52.181955+00
\.


--
-- Data for Name: questions; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.questions (id, type, content, options, answer, score, tags, difficulty, bank_id, explanation) FROM stdin;
1	single	Test Q	["A", "B"]	A	1	[]	1	1	Test explanation
12	single	谁是高手	["\\u4f60", "\\u6211", "\\u4ed6", "\\u5979"]	我	1	[]	1	1	\N
13	multiple	我是什么身份	["\\u4eba", "\\u4e2d\\u56fd\\u4eba", "\\u5b66\\u751f", "\\u8001\\u5e08"]	["人", "中国人", "学生"]	1	[]	1	1	\N
14	judge	我是傻逼吗	null	错误	1	[]	1	1	\N
18	single	谁是高手	["\\u4f60", "\\u6211", "\\u4ed6", "\\u5979"]	我	1	[]	1	1	\N
19	multiple	我是什么身份	["\\u4eba", "\\u4e2d\\u56fd\\u4eba", "\\u5b66\\u751f", "\\u8001\\u5e08"]	["人", "中国人", "学生"]	1	[]	1	1	\N
20	judge	我是傻逼吗	null	错误	1	[]	1	1	\N
21	single	你最喜欢什么时间	["9\\u6708\\u5e95", "10\\u6708\\u5e95", "11\\u6708\\u5e95", "12\\u6708\\u5e95"]	9月底	1	[]	1	1	\N
9	single	谁是高手	["\\u4f60", "\\u6211", "\\u4ed6", "\\u5979"]	B	1	[]	1	1	\N
10	multiple	我是什么身份	["\\u4eba", "\\u4e2d\\u56fd\\u4eba", "\\u5b66\\u751f", "\\u8001\\u5e08"]	ABC	1	[]	1	1	\N
11	judge	我是傻逼吗	null	×	1	[]	1	1	\N
3	single	中国的首都是？	["\\u5317\\u4eac", "\\u4e0a\\u6d77", "\\u5e7f\\u5dde", "\\u6df1\\u5733"]	北京	1	["\\u5730\\u7406"]	1	1	\N
4	single	Python中定义函数的关键字是？	["function", "def", "define", "func"]	def	1	["Python\\u57fa\\u7840"]	1	1	\N
5	multiple	以下哪些是关系型数据库？	["MySQL", "Redis", "MongoDB", "PostgreSQL"]	MySQL,PostgreSQL	1	["\\u6570\\u636e\\u5e93"]	2	1	\N
6	judge	地球是太阳系最大的行星。	null	错	1	["\\u5929\\u6587"]	1	1	\N
7	fill	Python中获取列表长度的函数是______	null	len	1	["Python\\u57fa\\u7840"]	1	1	\N
8	essay	请简述RESTful API的设计原则	null	资源导向、统一接口、无状态	1	["\\u5f00\\u53d1\\u89c4\\u8303"]	3	1	\N
2	single	1+1=?	["0", "1", "2", "3"]	2	1	["math"]	1	1	1+1 等于 2，这是基础算术。
15	single	谁是高手	["\\u4f60", "\\u6211", "\\u4ed6", "\\u5979"]	我	1	[]	1	1	\N
16	multiple	我是什么身份	["\\u4eba", "\\u4e2d\\u56fd\\u4eba", "\\u5b66\\u751f", "\\u8001\\u5e08"]	["人", "中国人", "学生"]	1	[]	1	1	\N
17	judge	我是傻逼吗	null	错误	1	[]	1	1	\N
\.


--
-- Data for Name: users; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.users (id, username, password_hash, role, create_time) FROM stdin;
1	admin	$2b$12$ozRh2MVP.eFV0ngWk7/I7uNaCjHP1IQFm0wHNtkh/m0XcGq.P.3AC	admin	2026-05-25 00:45:52.219126+00
\.


--
-- Data for Name: wrongs; Type: TABLE DATA; Schema: public; Owner: postgres
--

COPY public.wrongs (id, user_id, question_id, last_attempt, wrong_count, streak, mastered) FROM stdin;
\.


--
-- Name: attempts_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.attempts_id_seq', 2, true);


--
-- Name: exam_sections_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.exam_sections_id_seq', 2, true);


--
-- Name: exams_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.exams_id_seq', 2, true);


--
-- Name: knowledge_supplements_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.knowledge_supplements_id_seq', 2, true);


--
-- Name: password_reset_requests_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.password_reset_requests_id_seq', 1, false);


--
-- Name: question_banks_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.question_banks_id_seq', 4, true);


--
-- Name: questions_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.questions_id_seq', 21, true);


--
-- Name: users_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.users_id_seq', 1, true);


--
-- Name: wrongs_id_seq; Type: SEQUENCE SET; Schema: public; Owner: postgres
--

SELECT pg_catalog.setval('public.wrongs_id_seq', 1, false);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: attempts attempts_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.attempts
    ADD CONSTRAINT attempts_pkey PRIMARY KEY (id);


--
-- Name: exam_sections exam_sections_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.exam_sections
    ADD CONSTRAINT exam_sections_pkey PRIMARY KEY (id);


--
-- Name: exams exams_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.exams
    ADD CONSTRAINT exams_pkey PRIMARY KEY (id);


--
-- Name: knowledge_supplements knowledge_supplements_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.knowledge_supplements
    ADD CONSTRAINT knowledge_supplements_pkey PRIMARY KEY (id);


--
-- Name: password_reset_requests password_reset_requests_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.password_reset_requests
    ADD CONSTRAINT password_reset_requests_pkey PRIMARY KEY (id);


--
-- Name: question_banks question_banks_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.question_banks
    ADD CONSTRAINT question_banks_pkey PRIMARY KEY (id);


--
-- Name: questions questions_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.questions
    ADD CONSTRAINT questions_pkey PRIMARY KEY (id);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: users users_username_key; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_username_key UNIQUE (username);


--
-- Name: wrongs wrongs_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.wrongs
    ADD CONSTRAINT wrongs_pkey PRIMARY KEY (id);


--
-- Name: ix_attempts_exam_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_attempts_exam_id ON public.attempts USING btree (exam_id);


--
-- Name: ix_attempts_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_attempts_id ON public.attempts USING btree (id);


--
-- Name: ix_attempts_user_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_attempts_user_id ON public.attempts USING btree (user_id);


--
-- Name: ix_exam_sections_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_exam_sections_id ON public.exam_sections USING btree (id);


--
-- Name: ix_exams_bank_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_exams_bank_id ON public.exams USING btree (bank_id);


--
-- Name: ix_exams_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_exams_id ON public.exams USING btree (id);


--
-- Name: ix_knowledge_supplements_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_knowledge_supplements_id ON public.knowledge_supplements USING btree (id);


--
-- Name: ix_knowledge_supplements_question_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_knowledge_supplements_question_id ON public.knowledge_supplements USING btree (question_id);


--
-- Name: ix_knowledge_supplements_user_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_knowledge_supplements_user_id ON public.knowledge_supplements USING btree (user_id);


--
-- Name: ix_password_reset_requests_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_password_reset_requests_id ON public.password_reset_requests USING btree (id);


--
-- Name: ix_password_reset_requests_username; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_password_reset_requests_username ON public.password_reset_requests USING btree (username);


--
-- Name: ix_question_banks_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_question_banks_id ON public.question_banks USING btree (id);


--
-- Name: ix_questions_bank_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_questions_bank_id ON public.questions USING btree (bank_id);


--
-- Name: ix_questions_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_questions_id ON public.questions USING btree (id);


--
-- Name: ix_users_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_users_id ON public.users USING btree (id);


--
-- Name: ix_users_username; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_users_username ON public.users USING btree (username);


--
-- Name: ix_wrongs_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_wrongs_id ON public.wrongs USING btree (id);


--
-- Name: ix_wrongs_user_id; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX ix_wrongs_user_id ON public.wrongs USING btree (user_id);


--
-- Name: exam_sections exam_sections_exam_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.exam_sections
    ADD CONSTRAINT exam_sections_exam_id_fkey FOREIGN KEY (exam_id) REFERENCES public.exams(id) ON DELETE CASCADE;


--
-- Name: exams exams_bank_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.exams
    ADD CONSTRAINT exams_bank_id_fkey FOREIGN KEY (bank_id) REFERENCES public.question_banks(id) ON DELETE SET NULL;


--
-- Name: exams exams_creator_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.exams
    ADD CONSTRAINT exams_creator_id_fkey FOREIGN KEY (creator_id) REFERENCES public.users(id);


--
-- Name: knowledge_supplements knowledge_supplements_question_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.knowledge_supplements
    ADD CONSTRAINT knowledge_supplements_question_id_fkey FOREIGN KEY (question_id) REFERENCES public.questions(id) ON DELETE CASCADE;


--
-- Name: knowledge_supplements knowledge_supplements_reviewer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.knowledge_supplements
    ADD CONSTRAINT knowledge_supplements_reviewer_id_fkey FOREIGN KEY (reviewer_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: knowledge_supplements knowledge_supplements_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.knowledge_supplements
    ADD CONSTRAINT knowledge_supplements_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: questions questions_bank_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.questions
    ADD CONSTRAINT questions_bank_id_fkey FOREIGN KEY (bank_id) REFERENCES public.question_banks(id) ON DELETE SET NULL;


--
-- PostgreSQL database dump complete
--

\unrestrict eoUMXr39E4v1rouaOHpQWKhHkSpMiNZnfaSFQdfT08vFvnxUwq4Y67c82WZxzfX

