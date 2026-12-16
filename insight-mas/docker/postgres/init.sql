DO
$$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'insight_reader') THEN
        CREATE ROLE insight_reader LOGIN PASSWORD 'insight_reader';
    END IF;
END
$$;

GRANT CONNECT ON DATABASE insight_mas TO insight_reader;

CREATE TABLE IF NOT EXISTS public.sales (
    order_id BIGINT PRIMARY KEY,
    order_date DATE NOT NULL,
    region TEXT NOT NULL,
    category TEXT NOT NULL,
    channel TEXT NOT NULL,
    revenue NUMERIC(14, 2) NOT NULL,
    quantity INTEGER NOT NULL,
    cost NUMERIC(14, 2) NOT NULL
);

GRANT USAGE ON SCHEMA public TO insight_reader;
GRANT SELECT ON TABLE public.sales TO insight_reader;

