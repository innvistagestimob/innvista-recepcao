-- RMS: o que o painel de preços (public/precos.html) precisa no banco.
--
-- Duas tabelas novas na área rm e três funções em public. As funções só
-- respondem para a conta master (a mesma regra da auditoria, aud_is_master);
-- qualquer outro login recebe "sem acesso".
--
-- Nada aqui grava na Stays nem no PriceLabs: mín/base/máx são os parâmetros
-- do RMS próprio, guardados só no Supabase.

create table rm.parametro_preco (
  listing_id     text primary key,
  preco_min      numeric(10,2),
  preco_base     numeric(10,2),
  preco_max      numeric(10,2),
  origem         text not null default 'painel',   -- 'pricelabs' = copiado do PriceLabs na carga inicial
  atualizado_em  timestamptz not null default now(),
  atualizado_por text
);
alter table rm.parametro_preco enable row level security;

-- Toda mudança feita no painel fica registrada: quem, quando, de quanto para quanto.
create table rm.parametro_preco_log (
  id         bigint generated always as identity primary key,
  listing_id text not null,
  antes      jsonb,
  depois     jsonb not null,
  obs        text,
  por        text,
  em         timestamptz not null default now()
);
alter table rm.parametro_preco_log enable row level security;


-- Lista de apartamentos com mín/base/máx e o resumo do que está publicado.
--
-- O calendário vem da coleta diária (rm.calendario_historico). Enquanto ela
-- não tiver rodado, usa o retrato avulso de rm.snapshot_preco_dia e diz isso
-- em "fonte", para o painel avisar que o dado é antigo.
create or replace function public.rm_painel_resumo(p_dias int default 30)
returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare
  v_hoje  date := (now() at time zone 'America/Sao_Paulo')::date;
  v_fim   date;
  v_fonte text;
  v_ref   date;
  v_out   jsonb;
begin
  if not public.aud_is_master() then raise exception 'sem acesso'; end if;
  v_fim := v_hoje + least(greatest(coalesce(p_dias, 30), 1), 365) - 1;

  if exists (select 1 from rm.calendario_historico where valido_ate is null) then
    v_fonte := 'coleta';
    select max(valido_de) into v_ref from rm.calendario_historico where valido_ate is null;
  else
    v_fonte := 'retrato';
    select max(data_snapshot) into v_ref from rm.snapshot_preco_dia;
  end if;

  with cal as (
    select listing_id, data_estadia, preco_base as preco, min_stay, avail
      from rm.calendario_historico
     where v_fonte = 'coleta' and valido_ate is null and fonte = 'stays_calendar'
       and data_estadia between v_hoje and v_fim
    union all
    select listing_id, data_estadia, preco, min_stay, avail from (
      select distinct on (listing_id, data_estadia)
             listing_id, data_estadia, preco_brl as preco, min_stay_faixa as min_stay, avail
        from rm.snapshot_preco_dia
       where v_fonte = 'retrato' and data_snapshot = v_ref
         and data_estadia between v_hoje and v_fim
       order by listing_id, data_estadia, min_stay_faixa) s
  ),
  est as (
    select listing_id,
           min(preco) as pub_min, round(avg(preco), 0) as pub_med, max(preco) as pub_max,
           count(*) as dias, count(*) filter (where avail > 0) as dias_livres,
           min(min_stay) as min_stay
      from cal where preco is not null group by listing_id
  )
  select jsonb_build_object(
    'fonte', v_fonte, 'referencia', v_ref, 'de', v_hoje, 'ate', v_fim,
    'imoveis', coalesce(jsonb_agg(jsonb_build_object(
        'id', l.id, 'nome', l.nome,
        'predio', btrim(regexp_replace(l.nome, '\s*\d+.*$', '')),
        'mestre_id', g.mestre_id, 'mestre_nome', lm.nome, 'grupo_tipo', g.tipo,
        'min', p.preco_min, 'base', p.preco_base, 'max', p.preco_max,
        'origem', p.origem, 'atualizado_em', p.atualizado_em,
        'pub_min', e.pub_min, 'pub_med', e.pub_med, 'pub_max', e.pub_max,
        'dias', e.dias, 'dias_livres', e.dias_livres, 'min_stay', e.min_stay
      ) order by l.nome), '[]'::jsonb))
    into v_out
    from public.listings l
    left join rm.grupo_estoque g   on g.listing_id = l.id
    left join public.listings lm   on lm.id = g.mestre_id
    -- Unidade de grupo usa os parâmetros do anúncio mestre.
    left join rm.parametro_preco p on p.listing_id = coalesce(g.mestre_id, l.id)
    left join est e                on e.listing_id = l.id
   where l.ativo;
  return v_out;
end $$;


-- Calendário dia a dia de um apartamento, com todas as faixas de estadia.
create or replace function public.rm_painel_calendario(p_listing text, p_dias int default 90)
returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare
  v_hoje date := (now() at time zone 'America/Sao_Paulo')::date;
  v_fim  date;
  v_ref  date;
  v_out  jsonb;
begin
  if not public.aud_is_master() then raise exception 'sem acesso'; end if;
  v_fim := v_hoje + least(greatest(coalesce(p_dias, 90), 1), 365) - 1;

  if exists (select 1 from rm.calendario_historico where valido_ate is null) then
    select coalesce(jsonb_agg(jsonb_build_object(
             'd', data_estadia, 'preco', preco_base, 'min_stay', min_stay,
             'avail', avail, 'precos', precos) order by data_estadia), '[]'::jsonb)
      into v_out
      from rm.calendario_historico
     where listing_id = p_listing and valido_ate is null and fonte = 'stays_calendar'
       and data_estadia between v_hoje and v_fim;
  else
    select max(data_snapshot) into v_ref from rm.snapshot_preco_dia;
    select coalesce(jsonb_agg(dia order by (dia->>'d')), '[]'::jsonb) into v_out from (
      select jsonb_build_object(
               'd', data_estadia,
               'preco', (array_agg(preco_brl order by min_stay_faixa))[1],
               'min_stay', min(min_stay_faixa),
               'avail', max(avail),
               'precos', jsonb_object_agg(min_stay_faixa::text, preco_brl)) as dia
        from rm.snapshot_preco_dia
       where listing_id = p_listing and data_snapshot = v_ref
         and data_estadia between v_hoje and v_fim
       group by data_estadia) s;
  end if;
  return v_out;
end $$;


-- Salva mín/base/máx de um apartamento e registra a mudança.
-- Em unidade de grupo, o que muda é o anúncio mestre.
create or replace function public.rm_painel_salvar(
  p_listing text, p_min numeric, p_base numeric, p_max numeric, p_obs text default null)
returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_alvo  text;
  v_quem  text := coalesce((select auth.jwt() ->> 'email'), (select auth.uid())::text);
  v_antes jsonb;
  v_novo  jsonb;
begin
  if not public.aud_is_master() then raise exception 'sem acesso'; end if;
  if p_min is null or p_base is null or p_max is null then
    raise exception 'Informe mínimo, base e máximo.';
  end if;
  if p_min <= 0 or p_min > p_base or p_base > p_max then
    raise exception 'Os valores precisam respeitar: 0 < mínimo <= base <= máximo.';
  end if;
  if not exists (select 1 from public.listings where id = p_listing) then
    raise exception 'Apartamento não encontrado.';
  end if;

  select coalesce((select mestre_id from rm.grupo_estoque where listing_id = p_listing), p_listing)
    into v_alvo;
  select jsonb_build_object('min', preco_min, 'base', preco_base, 'max', preco_max)
    into v_antes from rm.parametro_preco where listing_id = v_alvo;
  v_novo := jsonb_build_object('min', p_min, 'base', p_base, 'max', p_max);

  insert into rm.parametro_preco as t
         (listing_id, preco_min, preco_base, preco_max, origem, atualizado_em, atualizado_por)
  values (v_alvo, p_min, p_base, p_max, 'painel', now(), v_quem)
  on conflict (listing_id) do update
     set preco_min = excluded.preco_min, preco_base = excluded.preco_base,
         preco_max = excluded.preco_max, origem = 'painel',
         atualizado_em = now(), atualizado_por = v_quem;

  insert into rm.parametro_preco_log (listing_id, antes, depois, obs, por)
  values (v_alvo, v_antes, v_novo, nullif(btrim(coalesce(p_obs, '')), ''), v_quem);

  return jsonb_build_object('listing_id', v_alvo) || v_novo;
end $$;

revoke all on function public.rm_painel_resumo(int)                             from public, anon;
revoke all on function public.rm_painel_calendario(text, int)                   from public, anon;
revoke all on function public.rm_painel_salvar(text, numeric, numeric, numeric, text) from public, anon;
grant execute on function public.rm_painel_resumo(int)                             to authenticated;
grant execute on function public.rm_painel_calendario(text, int)                   to authenticated;
grant execute on function public.rm_painel_salvar(text, numeric, numeric, numeric, text) to authenticated;
