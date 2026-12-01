// Consola del harness externo (PoC): controles de la organizacion y de cada agente, via el proxy /harness-consola.
import {
  Content,
  Header,
  InfoCard,
  Page,
  Progress,
  ResponseErrorPanel,
} from '@backstage/core-components';
import {
  discoveryApiRef,
  fetchApiRef,
  useApi,
} from '@backstage/core-plugin-api';
import {
  Box,
  Button,
  ButtonGroup,
  Chip,
  Grid,
  List,
  ListItem,
  ListItemText,
  makeStyles,
  Switch,
  Tab,
  Tabs,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  Typography,
} from '@material-ui/core';
import PublicIcon from '@material-ui/icons/Public';
import ExtensionIcon from '@material-ui/icons/Extension';
import { useCallback, useEffect, useState } from 'react';
import {
  MemoriaPlataforma,
  ProbarAgentes,
  Skill,
  SkillsPlataforma,
  VerificacionPlataforma,
} from './HarnessPiezas';

type Valor = 'heredar' | 'permitir' | 'bloquear';
type McpOrg = {
  nombre: string;
  scope: string;
  usa_internet: boolean;
  estado: 'habilitado' | 'bloqueado';
};
type McpAgente = {
  nombre: string;
  control: Valor;
  usa_internet: boolean;
  permitido: boolean;
  motivo: string;
};
type Agente = {
  nombre: string;
  titulo: string;
  client_id: string | null;
  internet_directo: boolean;
  internet: {
    control: Valor;
    permitido: boolean;
    motivo: string;
    red_cortada: boolean;
  };
  mcps: McpAgente[];
};
type Estado = {
  internet: 'permitido' | 'bloqueado';
  mcps: McpOrg[];
  agentes: Agente[];
};
type Decision = {
  cambio?: boolean;
  detalle?: string;
  agente?: string;
  mcp?: string;
  tool?: string;
  resultado?: string;
  motivos?: string[];
};

const useStyles = makeStyles(theme => ({
  ok: { backgroundColor: '#e3f1ea', color: '#127a4a', fontWeight: 600 },
  no: { backgroundColor: '#fdecea', color: '#b42318', fontWeight: 600 },
  amb: { backgroundColor: '#fff4dc', color: '#8a5a00', fontWeight: 600 },
  sub: { color: theme.palette.text.secondary, marginBottom: theme.spacing(1) },
  filaInternet: {
    backgroundColor: theme.palette.type === 'dark' ? '#2a2f36' : '#f6f8fb',
  },
  nombre: {
    display: 'flex',
    alignItems: 'center',
    gap: theme.spacing(1),
    minWidth: 200,
    whiteSpace: 'nowrap',
  },
  tabla: { overflowX: 'auto' },
  seleccionado: { borderLeft: `4px solid ${theme.palette.primary.main}` },
  boton: { textTransform: 'none', minWidth: 78 },
}));

const ETIQUETA: Record<Valor, string> = {
  heredar: 'Heredar',
  permitir: 'Permitir',
  bloquear: 'Bloquear',
};

export const HarnessConsolaPage = () => {
  const c = useStyles();
  const discovery = useApi(discoveryApiRef);
  const fetchApi = useApi(fetchApiRef);
  const [estado, setEstado] = useState<Estado>();
  const [decisiones, setDecisiones] = useState<Decision[]>([]);
  const [error, setError] = useState<Error>();
  const [ocupado, setOcupado] = useState(false);
  const [elegido, setElegido] = useState<string>();
  const [pestana, setPestana] = useState(0);
  const [borrador, setBorrador] = useState<Partial<Skill>>();
  const limpiarBorrador = useCallback(() => setBorrador(undefined), []);

  const llamar = useCallback(
    async (ruta: string, cuerpo?: object, metodo?: string) => {
      const base = `${await discovery.getBaseUrl('proxy')}/harness-consola`;
      const r = await fetchApi.fetch(`${base}/${ruta}`, {
        method: metodo ?? (cuerpo ? 'POST' : 'GET'),
        headers: cuerpo ? { 'Content-Type': 'application/json' } : undefined,
        body: cuerpo ? JSON.stringify(cuerpo) : undefined,
      });
      if (!r.ok) throw new Error(`La consola respondió ${r.status}`);
      return r.json();
    },
    [discovery, fetchApi],
  );

  const cargar = useCallback(async () => {
    try {
      const e: Estado = await llamar('api/estado');
      setEstado(e);
      setElegido(actual => actual ?? e.agentes[0]?.nombre);
      setError(undefined);
    } catch (e) {
      setError(e as Error);
    }
  }, [llamar]);

  const cargarDecisiones = useCallback(async () => {
    try {
      setDecisiones(await llamar('api/decisiones'));
    } catch {
      // se reintenta en el siguiente ciclo
    }
  }, [llamar]);

  useEffect(() => {
    cargar();
    cargarDecisiones();
    const a = setInterval(cargarDecisiones, 5000);
    const b = setInterval(cargar, 15000);
    return () => {
      clearInterval(a);
      clearInterval(b);
    };
  }, [cargar, cargarDecisiones]);

  const cambiar = async (ruta: string, cuerpo: object) => {
    setOcupado(true);
    try {
      setEstado(await llamar(ruta, cuerpo));
      await cargarDecisiones();
    } catch (e) {
      setError(e as Error);
    } finally {
      setOcupado(false);
    }
  };

  if (error && !estado) return <ResponseErrorPanel error={error} />;
  if (!estado) return <Progress />;

  const agente = estado.agentes.find(a => a.nombre === elegido);
  const internetOrg = estado.internet === 'permitido';

  const selector = (recurso: string, valor: Valor) => (
    <ButtonGroup size="small" disabled={ocupado}>
      {(['heredar', 'permitir', 'bloquear'] as Valor[]).map(v => {
        let color: 'default' | 'primary' | 'secondary' = 'default';
        if (valor === v) color = v === 'bloquear' ? 'secondary' : 'primary';
        return (
          <Button
            key={v}
            className={c.boton}
            variant={valor === v ? 'contained' : 'outlined'}
            color={color}
            onClick={() =>
              cambiar(`api/agentes/${agente?.nombre}`, { recurso, valor: v })
            }
          >
            {ETIQUETA[v]}
          </Button>
        );
      })}
    </ButtonGroup>
  );

  const efectivo = (ok: boolean, motivo: string) => (
    <Box>
      <Chip
        size="small"
        className={ok ? c.ok : c.no}
        label={ok ? 'Permitido' : 'Bloqueado'}
      />
      <Typography
        variant="caption"
        color="textSecondary"
        style={{ marginLeft: 8 }}
      >
        {motivo}
      </Typography>
    </Box>
  );

  const resultado = (r?: string) => {
    if (r === 'allow') return { clase: c.ok, texto: 'Permitido' };
    if (r === 'approval') return { clase: c.amb, texto: 'Espera aprobación' };
    return { clase: c.no, texto: 'Negado' };
  };

  return (
    <Page themeId="tool">
      <Header
        title="Harness externo de agentes"
        subtitle="Lo que la plataforma le da a cada agente (memoria, skills, verificación) y lo que controla (permisos). Todo sin tocar el código de ningún agente."
      />
      <Content>
        <Tabs
          value={pestana}
          onChange={(_e, v) => setPestana(v)}
          indicatorColor="primary"
          textColor="primary"
          variant="scrollable"
          style={{ marginBottom: 16 }}
        >
          <Tab label="Probar agentes" />
          <Tab label="Skills" />
          <Tab label="Memoria" />
          <Tab label="Verificación" />
          <Tab label="Permisos y control" />
        </Tabs>
        {pestana === 0 && <ProbarAgentes llamar={llamar} />}
        {pestana === 1 && (
          <SkillsPlataforma llamar={llamar} borrador={borrador} limpiarBorrador={limpiarBorrador} />
        )}
        {pestana === 2 && <MemoriaPlataforma llamar={llamar} />}
        {pestana === 3 && (
          <VerificacionPlataforma
            llamar={llamar}
            crearSkill={s => {
              setBorrador(s);
              setPestana(1);
            }}
          />
        )}
        {pestana === 4 && (
        <Grid container spacing={3}>
          <Grid item xs={12}>
            <InfoCard title="Controles de la organización">
              <Typography variant="body2" className={c.sub}>
                Aplican a todos los agentes, salvo que un agente tenga su propio
                control.
              </Typography>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Recurso</TableCell>
                    <TableCell>Estado</TableCell>
                    <TableCell align="right">Habilitado</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  <TableRow className={c.filaInternet}>
                    <TableCell>
                      <div className={c.nombre}>
                        <PublicIcon fontSize="small" />
                        <div>
                          <Typography variant="body2">Internet</Typography>
                          <Typography variant="caption" color="textSecondary">
                            MCPs que salen a internet y salida directa de los
                            agentes
                          </Typography>
                        </div>
                      </div>
                    </TableCell>
                    <TableCell>
                      <Chip
                        size="small"
                        className={internetOrg ? c.ok : c.no}
                        label={internetOrg ? 'Permitido' : 'Bloqueado'}
                      />
                    </TableCell>
                    <TableCell align="right">
                      <Switch
                        color="primary"
                        checked={internetOrg}
                        disabled={ocupado}
                        onChange={() =>
                          cambiar('api/internet', {
                            estado: internetOrg ? 'bloqueado' : 'permitido',
                          })
                        }
                      />
                    </TableCell>
                  </TableRow>
                  {estado.mcps.map(m => {
                    const on = m.estado === 'habilitado';
                    return (
                      <TableRow key={m.nombre}>
                        <TableCell>
                          <div className={c.nombre}>
                            <ExtensionIcon fontSize="small" />
                            <div>
                              <Typography variant="body2">{m.nombre}</Typography>
                              {m.usa_internet && (
                                <Typography
                                  variant="caption"
                                  color="textSecondary"
                                >
                                  sale a internet
                                </Typography>
                              )}
                            </div>
                          </div>
                        </TableCell>
                        <TableCell>
                          <Chip
                            size="small"
                            className={on ? c.ok : c.no}
                            label={on ? 'Habilitado' : 'Bloqueado'}
                          />
                        </TableCell>
                        <TableCell align="right">
                          <Switch
                            color="primary"
                            checked={on}
                            disabled={ocupado}
                            onChange={() =>
                              cambiar('api/mcps', {
                                mcp: m.nombre,
                                estado: on ? 'bloqueado' : 'habilitado',
                              })
                            }
                          />
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </InfoCard>
          </Grid>

          <Grid item xs={12}>
            <InfoCard title="Agentes">
              <Grid container spacing={2}>
                <Grid item xs={12} md={3}>
                  <List dense disablePadding>
                    {estado.agentes.map(a => {
                      const bloqueos =
                        a.mcps.filter(m => !m.permitido).length +
                        (a.internet.permitido ? 0 : 1);
                      return (
                        <ListItem
                          key={a.nombre}
                          button
                          selected={a.nombre === elegido}
                          className={
                            a.nombre === elegido ? c.seleccionado : undefined
                          }
                          onClick={() => setElegido(a.nombre)}
                        >
                          <ListItemText
                            primary={a.titulo}
                            secondary={
                              bloqueos
                                ? `${bloqueos} recurso(s) bloqueado(s)`
                                : 'Todo permitido'
                            }
                          />
                        </ListItem>
                      );
                    })}
                  </List>
                </Grid>
                <Grid item xs={12} md={9}>
                  {agente && (
                    <>
                      <Typography variant="h6">{agente.titulo}</Typography>
                      <Typography
                        variant="caption"
                        color="textSecondary"
                        component="div"
                        style={{ marginBottom: 8 }}
                      >
                        {agente.nombre} ·{' '}
                        {agente.client_id
                          ? `Cognito ${agente.client_id}`
                          : 'sin MCPs: sale a internet desde su código'}
                      </Typography>
                      <Typography variant="body2" className={c.sub}>
                        Heredar sigue la regla de la organización. Permitir y
                        Bloquear aplican solo a este agente y ganan sobre la
                        organización. Permitir no reemplaza su identidad: necesita
                        el permiso del MCP en Cognito.
                      </Typography>
                      <div className={c.tabla}>
                      <Table size="small">
                        <TableHead>
                          <TableRow>
                            <TableCell>Recurso</TableCell>
                            <TableCell>Control del agente</TableCell>
                            <TableCell>Resultado</TableCell>
                          </TableRow>
                        </TableHead>
                        <TableBody>
                          <TableRow className={c.filaInternet}>
                            <TableCell>
                              <div className={c.nombre}>
                                <PublicIcon fontSize="small" />
                                <div>
                                  <Typography variant="body2">Internet</Typography>
                                  <Typography
                                    variant="caption"
                                    color="textSecondary"
                                  >
                                    {agente.internet.red_cortada
                                      ? 'red: salida cortada'
                                      : 'red: salida abierta'}
                                  </Typography>
                                </div>
                              </div>
                            </TableCell>
                            <TableCell>
                              {selector('internet', agente.internet.control)}
                            </TableCell>
                            <TableCell>
                              {efectivo(
                                agente.internet.permitido,
                                agente.internet.motivo,
                              )}
                            </TableCell>
                          </TableRow>
                          {agente.mcps.map(m => (
                            <TableRow key={m.nombre}>
                              <TableCell>
                                <div className={c.nombre}>
                                  <ExtensionIcon fontSize="small" />
                                  <div>
                                    <Typography variant="body2">
                                      {m.nombre}
                                    </Typography>
                                    {m.usa_internet && (
                                      <Typography
                                        variant="caption"
                                        color="textSecondary"
                                      >
                                        sale a internet
                                      </Typography>
                                    )}
                                  </div>
                                </div>
                              </TableCell>
                              <TableCell>{selector(m.nombre, m.control)}</TableCell>
                              <TableCell>{efectivo(m.permitido, m.motivo)}</TableCell>
                            </TableRow>
                          ))}
                        </TableBody>
                      </Table>
                      </div>
                    </>
                  )}
                </Grid>
              </Grid>
            </InfoCard>
          </Grid>

          <Grid item xs={12}>
            <InfoCard title="Evidencia: últimas decisiones de la plataforma">
              <Typography variant="body2" className={c.sub}>
                Cada llamada de un agente a un MCP y cada cambio de reglas queda
                registrado. Se actualiza cada 5 segundos.
              </Typography>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Resultado</TableCell>
                    <TableCell>Agente</TableCell>
                    <TableCell>MCP · herramienta</TableCell>
                    <TableCell>Motivo</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {decisiones.map((d, i) => {
                    if (d.cambio) {
                      return (
                        <TableRow key={i}>
                          <TableCell>
                            <Chip size="small" className={c.amb} label="Cambio de reglas" />
                          </TableCell>
                          <TableCell>Plataforma</TableCell>
                          <TableCell>—</TableCell>
                          <TableCell>{d.detalle}</TableCell>
                        </TableRow>
                      );
                    }
                    const r = resultado(d.resultado);
                    return (
                      <TableRow key={i}>
                        <TableCell>
                          <Chip size="small" className={r.clase} label={r.texto} />
                        </TableCell>
                        <TableCell>{d.agente ?? 'sin identidad'}</TableCell>
                        <TableCell>
                          {d.mcp} · {d.tool}
                        </TableCell>
                        <TableCell>
                          {(d.motivos ?? []).join('; ') || 'Cumple las reglas'}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </InfoCard>
          </Grid>
        </Grid>
        )}
      </Content>
    </Page>
  );
};
