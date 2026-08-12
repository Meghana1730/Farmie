import { NextResponse } from 'next/server';
import fs from 'fs';
import path from 'path';

export const revalidate = 0;

function getEscalationsFilePath(): string {
  if (process.env.FARMIE_LOG_DIR) {
    return path.join(process.env.FARMIE_LOG_DIR, 'escalations.json');
  }
  // Try relative to workspace root / backend
  const backendPath = path.join(process.cwd(), '..', 'backend', 'farm_log', 'escalations.json');
  if (fs.existsSync(backendPath)) {
    return backendPath;
  }
  const rootPath = path.join(process.cwd(), 'farm_log', 'escalations.json');
  if (fs.existsSync(rootPath)) {
    return rootPath;
  }
  return backendPath;
}

export async function GET() {
  try {
    const filePath = getEscalationsFilePath();
    if (!fs.existsSync(filePath)) {
      return NextResponse.json({ escalations: [] });
    }
    const content = fs.readFileSync(filePath, 'utf-8');
    const escalations = JSON.parse(content || '[]');
    return NextResponse.json({ escalations });
  } catch (error) {
    console.error('Failed to read escalations:', error);
    return NextResponse.json({ escalations: [], error: 'Failed to read escalations' }, { status: 500 });
  }
}

export async function PATCH(req: Request) {
  try {
    const body = await req.json();
    const { reference_id, status, notes } = body;

    if (!reference_id || !status) {
      return NextResponse.json({ error: 'reference_id and status are required' }, { status: 400 });
    }

    const filePath = getEscalationsFilePath();
    if (!fs.existsSync(filePath)) {
      return NextResponse.json({ error: 'No escalations found' }, { status: 404 });
    }

    const content = fs.readFileSync(filePath, 'utf-8');
    const escalations = JSON.parse(content || '[]');

    let updatedItem = null;
    const now = new Date().toISOString();

    for (const item of escalations) {
      if (item.reference_id === reference_id) {
        item.status = status;
        item.updated_at = now;
        if (notes !== undefined) {
          item.notes = notes;
        }
        updatedItem = item;
        break;
      }
    }

    if (!updatedItem) {
      return NextResponse.json({ error: `Escalation ${reference_id} not found` }, { status: 404 });
    }

    fs.writeFileSync(filePath, JSON.stringify(escalations, null, 2), 'utf-8');
    return NextResponse.json({ success: true, escalation: updatedItem });
  } catch (error) {
    console.error('Failed to update escalation status:', error);
    return NextResponse.json({ error: 'Failed to update escalation' }, { status: 500 });
  }
}
