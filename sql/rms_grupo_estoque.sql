-- RMS: unidades que compartilham preço e estoque (já aplicado no Supabase).
--
-- Uma linha por anúncio do grupo, inclusive o mestre, que aponta para si
-- mesmo. O preço é calculado por grupo e gravado só no mestre; a ocupação do
-- grupo é noites vendidas / (unidades x noites).
--
-- Os grupos vêm da Stays: GET /content/price-groups/{mestre} e
-- GET /content/clone-groups/{mestre}.

create table rm.grupo_estoque (
  listing_id    text primary key,
  mestre_id     text not null,
  tipo          text not null check (tipo in ('preco','clone')),
  nome_grupo    text,
  atualizado_em timestamptz not null default now()
);
create index grupo_estoque_mestre on rm.grupo_estoque (mestre_id);
alter table rm.grupo_estoque enable row level security;

insert into rm.grupo_estoque (listing_id, mestre_id, tipo, nome_grupo) values
 ('6744f7e90831f7abce517fcd','6744f7e90831f7abce517fcd','preco','Brera Studio NR 3 Pessoas'),  -- Brera 25 (mestre)
 ('674248b86868c79959b2905e','6744f7e90831f7abce517fcd','preco','Brera Studio NR 3 Pessoas'),  -- Brera 27
 ('67b4bcbad7ccbb03f76a8f8c','6744f7e90831f7abce517fcd','preco','Brera Studio NR 3 Pessoas'),  -- Brera 23
 ('67d7825a7c311e5538306ab1','67d7825a7c311e5538306ab1','clone','Studios'),                    -- AD 202 (mestre)
 ('67d84c344ff9a87d0172ff8a','67d7825a7c311e5538306ab1','clone','Studios'),                    -- AD 203 Helena
 ('67d84c348bad5f2511b57335','67d7825a7c311e5538306ab1','clone','Studios');                    -- AD 207 Helena
